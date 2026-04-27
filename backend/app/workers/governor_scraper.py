"""Governor press office scraper -- HTML-based, site-specific.

Polls governor newsroom pages for press releases, executive orders, and guidance
documents. Implements top-down diff (new-first) polling, break detection with
self-healing reconciliation, and governor transition auto-detection from titles.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import re
from datetime import date, datetime
from urllib.parse import urljoin

import feedparser
import httpx
import redis.asyncio as aioredis
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.dateutils import parse_html_event_date, parse_rss_event_date
from app.models.data_source import DataSourceStatus
from app.models.executive_order import ExecutiveOrder
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.models.press_event import PressEvent
from app.utils import classify_guidance_category, normalize_eo_title, strip_html
from app.workers.akamai_navigate_headers import AKAMAI_NAVIGATE_HEADERS
from app.workers.base import BaseWorker
from app.state_pack import STATE_CONFIGS, STATE_PACK_AVAILABLE, StateScraperConfig

logger = logging.getLogger(__name__)

# Many state sites (e.g. colorado.gov) return 403 for non-browser user agents.
_GOVERNOR_HTTP_HEADERS: dict[str, str] = dict(AKAMAI_NAVIGATE_HEADERS)

FAILURE_THRESHOLD = 3
GOVERNOR_DETECTION_THRESHOLD = 3
DAYS_BEFORE_MANUAL_ALERT = 30
TERM_WARNING_DAYS = 60


# Universal fallback formats for press-release date extraction.
# Tried after the per-state primary `date_format` so that pages whose visible
# text doesn't match the configured pattern (e.g. SharePoint-rendered WI feed
# emitting <time datetime="2026-04-15">Apr 15</time>, where we capture the
# datetime attribute) still produce a parseable timestamp.
_PRESS_DATE_FALLBACK_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%a, %d %b %Y %H:%M:%S %z",
)


def _extract_date_text(date_el) -> str:
    """Pull a date string out of a BeautifulSoup element.

    Prefers the HTML5 ``<time datetime="...">`` attribute (machine-readable),
    falling back to visible text. Many state press pages render only a short
    visible date (``Apr 15``) but expose the full ISO timestamp in the
    attribute, so attribute-first dramatically reduces null published_at.
    """
    if date_el is None:
        return ""
    dt_attr = date_el.get("datetime") if hasattr(date_el, "get") else None
    if dt_attr:
        return str(dt_attr).strip()
    return date_el.get_text(strip=True)


def _parse_press_date(text: str, primary_format: str | None) -> datetime | None:
    """Parse a press-release date string with a primary format + universal fallbacks."""
    if not text:
        return None
    formats: list[str] = []
    if primary_format:
        formats.append(primary_format)
    for fmt in _PRESS_DATE_FALLBACK_FORMATS:
        if fmt not in formats:
            formats.append(fmt)
    return parse_html_event_date(text, tuple(formats))


def _classify(title: str, url: str, detail_html: str | None = None) -> str:
    t = title.lower()
    if "executive order" in t or "proclamation" in t or "emergency declaration" in t:
        return "executive_order"
    if any(kw in t for kw in ("guidance", "advisory", "bulletin", "directive")):
        return "guidance"
    if detail_html and re.search(
        r"/documents/\d{4}-\d+\.pdf", detail_html,
    ):
        return "executive_order"
    return "press"


_STOP_WORDS = frozenset({
    "signs", "signed", "announces", "announced", "issues", "issued",
    "orders", "ordered", "declares", "declared", "directs", "directed",
    "vetoes", "vetoed", "releases", "released", "proposes", "proposed",
    "appoints", "appointed", "approves", "approved", "takes", "joins",
    "calls", "launches", "unveils", "creates", "establishes", "hosts",
    "commends", "condemns", "celebrates", "applauds", "highlights",
    "welcomes", "delivers", "supports", "opposes", "requests",
    "of", "and", "the", "to", "in", "on", "at", "for", "by",
})

_PREFIXES = [r"Governor", r"Gov\.", r"Gov"]


def _detect_governor_name(title: str, known_name: str) -> str | None:
    """Extract a new governor's name if the title references someone different.

    Captures full names including middle initials (e.g. "Governor Jane A. Smith").
    Falls back to last-name-only when no multi-word match is found.
    """
    known_last = known_name.split()[-1].lower()

    for prefix in _PREFIXES:
        pattern = prefix + r"\s+((?:[A-Z][a-z]*\.?\s+)*[A-Z][A-Za-z'-]+)"
        match = re.search(pattern, title)
        if not match:
            continue
        raw = match.group(1).strip()
        words = raw.split()
        cleaned: list[str] = []
        for w in words:
            if w.rstrip(".").lower() in _STOP_WORDS:
                break
            cleaned.append(w)
        if not cleaned:
            continue
        detected = " ".join(cleaned)
        detected_last = cleaned[-1].lower().rstrip("'s")
        if detected_last != known_last:
            return detected

    return None


def _slug_from_url(url: str) -> str:
    return url.rstrip("/").rsplit("/", maxsplit=1)[-1]


class GovernorScraperWorker(BaseWorker):
    """Top-down diff scraper for governor press offices with HTML parsing."""

    def get_source_name(self) -> str:
        return "governor_scraper"

    async def get_schedule(self) -> str:
        return "interval_minutes=120"

    async def poll(self) -> list[dict]:
        if not STATE_PACK_AVAILABLE:
            logger.debug("governor_scraper: state-pack not installed, skipping")
            return []

        results: list[dict] = []
        for abbr, config in STATE_CONFIGS.items():
            if config.skip:
                continue
            try:
                state_results = await self._poll_state(config)
                results.extend(state_results)
            except Exception:
                logger.exception("GovernorScraper failed for %s", abbr)
        return results

    async def _poll_state(self, config: StateScraperConfig) -> list[dict]:
        source_name = f"governor_scraper:{config.state_abbr}"
        jid = await self._get_jurisdiction_id(config.state_abbr)
        if jid is None:
            logger.warning("No jurisdiction for %s", config.state_abbr)
            return []

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers=_GOVERNOR_HTTP_HEADERS,
        ) as client:
            was_broken = await self._is_currently_broken(source_name)

            if config.skip_press:
                press_items: list[dict] = []
            else:
                press_items_result = await self._fetch_items(client, config)
                if press_items_result is None:
                    await self._record_failure(
                        source_name, "Zero items from press page",
                    )
                    return []
                press_items = press_items_result

            eo_items: list[dict] = []
            if config.eo_index_url and not config.skip_eo:
                eo_result = await self._fetch_eo_items(client, config)
                if eo_result:
                    eo_items = eo_result
                else:
                    logger.info(
                        "EO page returned no items for %s", config.state_abbr,
                    )

            all_items = press_items + eo_items

            if not all_items:
                if not config.skip_press:
                    await self._record_failure(
                        source_name, "Zero items total",
                    )
                return []

            results = await self._persist_items(
                client, all_items, config, jid, source_name,
            )

            if was_broken and len(all_items) > 0:
                logger.info(
                    "Self-heal triggered for %s — running full reconciliation",
                    config.state_abbr,
                )
                recon_results = await self._full_reconciliation(
                    client, config, jid, source_name,
                )
                results.extend(recon_results)
                await self._broadcast_event("scraper_recovery", {
                    "state": config.state_abbr,
                    "state_name": config.state_name,
                    "source": source_name,
                })

            await self._record_success(source_name, len(results))

        return results

    _WAF_SIGNATURES = (
        "validate.perfdrive.com", "shieldsquare", "stormcaster",
        "cf_chl_opt", "cf-browser-verification",
        "datadome", "perimeterx", "distil",
    )

    def _detect_waf_block(self, html: str) -> str | None:
        """Return the WAF name if the HTML looks like a bot-challenge page."""
        lower = html[:2000].lower()
        for sig in self._WAF_SIGNATURES:
            if sig in lower:
                return sig
        return None

    async def _fetch_and_parse(
        self,
        client: httpx.AsyncClient,
        url: str,
        config: StateScraperConfig,
        *,
        suppress_alerts: bool = False,
    ) -> list[dict] | None:
        """Fetch a page and parse items. Returns None on failure (zero items)."""
        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(url)
            if resp.status_code != 200:
                logger.warning(
                    "HTTP %d for %s (%s)", resp.status_code, config.state_abbr, url,
                )
                if not suppress_alerts and resp.status_code in (403, 404):
                    await self._broadcast_feed_dead(
                        config, url,
                        f"HTTP {resp.status_code} — page may have moved or is blocking requests",
                    )
                return None
        except httpx.HTTPError:
            logger.warning("HTTP error fetching %s", url)
            return None

        waf = self._detect_waf_block(resp.text)
        if waf:
            logger.warning(
                "WAF/bot protection detected for %s (%s): %s",
                config.state_abbr, url, waf,
            )
            await self._broadcast_feed_dead(
                config, url,
                f"Bot protection detected ({waf}) — site requires browser-based scraping",
            )
            return None

        soup = BeautifulSoup(resp.text, "lxml")
        li_elements = soup.select(config.item_selector)

        if not li_elements:
            return None

        items: list[dict] = []
        base = f"https://{config.base_domain}"

        for li in li_elements:
            a_tag = li.select_one(config.url_selector)
            if not a_tag or not a_tag.get("href"):
                continue

            title_el = li.select_one(config.title_selector)
            date_el = li.select_one(config.date_selector)

            title = title_el.get_text(strip=True) if title_el else ""
            date_text = _extract_date_text(date_el)
            href = a_tag["href"]

            if not title:
                continue

            full_url = urljoin(base, href)
            slug = _slug_from_url(href)

            parsed_date = _parse_press_date(date_text, config.date_format)

            items.append({
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
            })

        return items

    async def _fetch_items(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Dispatch to the appropriate fetch method based on parse_mode.

        Falls back to stealth browser scraping when the primary method
        fails due to WAF blocking or dead feeds.
        """
        mode = config.parse_mode
        if mode == "browser":
            url = config.index_url_pattern.format(year=date.today().year)
            return await self._fetch_browser(url, config, eo_mode=False)

        if mode == "rss":
            result = await self._fetch_rss(client, config)
        else:
            url = config.index_url_pattern.format(year=date.today().year)
            result = await self._fetch_and_parse(client, url, config)

        if result is not None:
            return result

        return await self._try_browser_fallback(config, eo_mode=False)

    async def _try_browser_fallback(
        self,
        config: StateScraperConfig,
        *,
        eo_mode: bool = False,
    ) -> list[dict] | None:
        """Attempt to scrape via stealth Playwright as a last resort.

        Skips fallback for RSS-mode states where the index URL is the feed
        URL itself (no HTML page to scrape with existing selectors).
        """
        if importlib.util.find_spec("playwright") is None:
            return None

        target_url = (
            config.eo_index_url if eo_mode
            else config.index_url_pattern.format(year=date.today().year)
        )
        if not target_url:
            return None

        if not eo_mode and config.parse_mode == "rss" and target_url == config.feed_url:
            logger.info(
                "Skipping browser fallback for %s — index URL is the RSS feed",
                config.state_abbr,
            )
            return None

        logger.info(
            "Attempting browser fallback for %s (%s)",
            config.state_abbr, target_url,
        )
        items = await self._fetch_browser(target_url, config, eo_mode=eo_mode)
        if items:
            logger.info(
                "Browser fallback succeeded for %s — got %d items",
                config.state_abbr, len(items),
            )
        return items

    async def _fetch_rss(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Fetch press items from an RSS feed."""
        feed_url = config.feed_url
        if not feed_url:
            return None

        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(feed_url)
            if resp.status_code == 404:
                logger.warning(
                    "RSS feed 404 for %s — feed URL likely moved: %s",
                    config.state_abbr, feed_url,
                )
                await self._broadcast_feed_dead(
                    config, feed_url, "HTTP 404 — feed URL no longer exists",
                )
                return None
            if resp.status_code >= 400:
                logger.warning(
                    "RSS HTTP %d for %s", resp.status_code, config.state_abbr,
                )
                return None
        except httpx.HTTPError:
            logger.warning("RSS HTTP error for %s", config.state_abbr)
            return None

        content_type = resp.headers.get("content-type", "")
        is_xml = any(
            t in content_type
            for t in ("xml", "rss", "atom", "text/xml", "application/xml")
        )
        looks_like_xml = resp.text.lstrip()[:100].startswith(("<?xml", "<rss", "<feed"))

        if not is_xml and not looks_like_xml:
            logger.warning(
                "RSS feed for %s returned non-XML content-type: %s",
                config.state_abbr, content_type,
            )
            await self._broadcast_feed_dead(
                config, feed_url,
                f"Feed returned HTML instead of XML (content-type: {content_type})",
            )
            return None

        feed = feedparser.parse(resp.text)
        if not feed.entries:
            logger.warning(
                "RSS feed for %s parsed but contained 0 entries", config.state_abbr,
            )
            return None

        items: list[dict] = []
        for entry in feed.entries:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            if not title or not link:
                continue

            slug = _slug_from_url(link)
            # Shared parser converts struct_time to naive UTC; the previous
            # fromtimestamp(mktime(...)) chain leaked the worker's local
            # timezone into the stored datetime.
            parsed_date = parse_rss_event_date(entry)
            date_text = entry.get("published") or entry.get("updated") or ""

            raw_summary = (
                entry.get("summary", "")
                or entry.get("description", "")
            )
            content_list = entry.get("content")
            if not raw_summary and isinstance(content_list, list) and content_list:
                raw_summary = content_list[0].get("value", "")
            summary = strip_html(raw_summary, 500) if raw_summary else None

            items.append({
                "title": title,
                "url": link,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
                "summary": summary,
            })

        return items if items else None

    async def _fetch_eo_items(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Dispatch to the appropriate EO fetch method based on eo_parse_mode.

        Falls back to stealth browser scraping when the primary method fails.
        """
        mode = config.eo_parse_mode or "html"
        if mode == "browser":
            url = config.eo_index_url
            if not url:
                return None
            return await self._fetch_browser(url, config, eo_mode=True)

        result: list[dict] | None = None
        if mode == "html":
            result = await self._fetch_eo_html(client, config)
        elif mode == "aspnet_form":
            result = await self._fetch_aspnet_form(client, config)
        elif mode == "coldfusion_url":
            result = await self._fetch_coldfusion_url(client, config)
        elif mode == "contentdm":
            result = await self._fetch_contentdm(client, config)
        else:
            logger.warning(
                "Unknown eo_parse_mode %s for %s", mode, config.state_abbr,
            )
            return None

        if result is not None:
            return result

        return await self._try_browser_fallback(config, eo_mode=True)

    async def _fetch_eo_html(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Fetch EOs from a dedicated HTML EO listing page."""
        if not config.eo_index_url:
            return None

        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(config.eo_index_url)
            if resp.status_code != 200:
                logger.warning(
                    "EO page HTTP %d for %s", resp.status_code, config.state_abbr,
                )
                return None
        except httpx.HTTPError:
            logger.warning("EO page HTTP error for %s", config.state_abbr)
            return None

        waf = self._detect_waf_block(resp.text)
        if waf:
            logger.warning(
                "WAF/bot protection on EO page for %s: %s", config.state_abbr, waf,
            )
            await self._broadcast_feed_dead(
                config, config.eo_index_url,
                f"Bot protection detected on EO page ({waf})",
            )
            return None

        soup = BeautifulSoup(resp.text, "lxml")
        item_sel = config.eo_item_selector or config.item_selector
        title_sel = config.eo_title_selector or config.title_selector
        date_sel = config.eo_date_selector or config.date_selector
        url_sel = config.eo_url_selector or config.url_selector
        dt_fmt = config.eo_date_format or config.date_format

        elements = soup.select(item_sel)
        if not elements:
            return None

        items: list[dict] = []
        base = f"https://{config.base_domain}"

        for el in elements:
            a_tag = el.select_one(url_sel)
            if not a_tag or not a_tag.get("href"):
                if el.name == "a" and el.get("href"):
                    a_tag = el
                else:
                    continue

            title_el = el.select_one(title_sel)
            date_el = el.select_one(date_sel)

            title = (
                title_el.get_text(strip=True) if title_el
                else a_tag.get_text(strip=True)
            )
            date_text = _extract_date_text(date_el)
            href = a_tag["href"]

            if not title:
                continue

            full_url = href if href.startswith("http") else urljoin(base, href)
            slug = _slug_from_url(href)

            parsed_date = _parse_press_date(date_text, dt_fmt)

            items.append({
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
                "classification": "executive_order",
            })

        return items if items else None

    async def _fetch_aspnet_form(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Fetch EOs from an ASP.NET WebForms page (KY pattern)."""
        form_url = config.aspnet_form_url or config.eo_index_url
        if not form_url:
            return None

        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(form_url)
            if resp.status_code != 200:
                return None
        except httpx.HTTPError:
            return None

        soup = BeautifulSoup(resp.text, "lxml")
        form_data: dict[str, str] = {}

        for hidden in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION"):
            el = soup.select_one(f'input[name="{hidden}"]')
            if el:
                form_data[hidden] = el.get("value", "")

        if config.aspnet_form_params:
            form_data.update(config.aspnet_form_params)

        actual_url = str(resp.url)

        try:
            await asyncio.sleep(config.crawl_delay)
            post_resp = await client.post(actual_url, data=form_data)
            if post_resp.status_code != 200:
                return None
        except httpx.HTTPError:
            return None

        result_soup = BeautifulSoup(post_resp.text, "lxml")
        item_sel = config.eo_item_selector or "table tr"
        elements = result_soup.select(item_sel)
        if not elements:
            return None

        items: list[dict] = []
        for el in elements:
            cells = el.select("td")
            if len(cells) < 2:
                continue

            a_tag = el.select_one("a")
            title = ""
            date_text = ""
            href = ""

            if config.eo_title_selector:
                t_el = el.select_one(config.eo_title_selector)
                title = t_el.get_text(strip=True) if t_el else ""
            else:
                title = cells[-1].get_text(strip=True)

            if config.eo_date_selector:
                d_el = el.select_one(config.eo_date_selector)
                date_text = d_el.get_text(strip=True) if d_el else ""
            elif len(cells) >= 2:
                date_text = cells[1].get_text(strip=True)

            if a_tag:
                href = a_tag.get("href", "")

            if not title:
                continue

            full_url = urljoin(actual_url, href) if href else ""
            slug = (
                _slug_from_url(href) if href
                else _slug_from_url(title.replace(" ", "-").lower()[:50])
            )

            dt_fmt = config.eo_date_format or "%m/%d/%y"
            parsed_date = _parse_press_date(date_text, dt_fmt)

            items.append({
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
                "classification": "executive_order",
            })

        return items if items else None

    async def _fetch_coldfusion_url(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Fetch EOs from a ColdFusion page with direct URL params (TX pattern)."""
        url = config.eo_index_url
        if not url:
            return None

        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(url)
            if resp.status_code != 200:
                return None
        except httpx.HTTPError:
            return None

        soup = BeautifulSoup(resp.text, "lxml")
        item_sel = config.eo_item_selector or "table tr"
        elements = soup.select(item_sel)
        if not elements:
            return None

        items: list[dict] = []
        for el in elements:
            cells = el.select("td")
            if len(cells) < 2:
                continue

            a_tag = el.select_one("a")
            title = ""
            date_text = ""
            href = ""

            if config.eo_title_selector:
                t_el = el.select_one(config.eo_title_selector)
                title = t_el.get_text(strip=True) if t_el else ""
            elif a_tag:
                title = a_tag.get_text(strip=True)
            elif cells:
                title = cells[0].get_text(strip=True)

            if config.eo_date_selector:
                d_el = el.select_one(config.eo_date_selector)
                date_text = d_el.get_text(strip=True) if d_el else ""

            if a_tag:
                href = a_tag.get("href", "")

            if not title:
                continue

            full_url = urljoin(str(resp.url), href) if href else ""
            slug = (
                _slug_from_url(href) if href
                else _slug_from_url(title.replace(" ", "-").lower()[:50])
            )

            dt_fmt = config.eo_date_format or "%m/%d/%Y"
            parsed_date = _parse_press_date(date_text, dt_fmt)

            items.append({
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
                "classification": "executive_order",
            })

        return items if items else None

    async def _fetch_contentdm(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Fetch EOs from ContentDM JSON API (KS pattern)."""
        cdm_url = config.contentdm_url
        if not cdm_url:
            return None

        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(cdm_url)
            if resp.status_code != 200:
                return None
        except httpx.HTTPError:
            return None

        try:
            data = resp.json()
        except Exception:
            return None

        records = data.get("records", [])
        if not records:
            return None

        items: list[dict] = []
        for rec in records:
            title = rec.get("title", "").strip()
            date_text = rec.get("date", "").strip()
            pointer = rec.get("pointer", rec.get("dmrecord", ""))
            collection = rec.get("collection", "p16884coll3")

            if not title:
                continue

            full_url = (
                f"https://kgi.contentdm.oclc.org/digital/collection/"
                f"{collection}/id/{pointer}"
                if pointer else ""
            )
            slug = (
                f"contentdm-{pointer}" if pointer
                else _slug_from_url(title.replace(" ", "-").lower()[:50])
            )

            parsed_date = parse_html_event_date(
                date_text, ("%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%Y"),
            ) if date_text else None

            items.append({
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
                "classification": "executive_order",
            })

        return items if items else None

    async def _launch_stealth_browser(self):
        """Launch a Playwright Chromium browser with anti-detection measures.

        Delegates to the shared stealth_browser module for the stealth JS
        and launch configuration so all workers share the same patches.
        """
        from playwright.async_api import async_playwright

        from app.workers.stealth_browser import _STEALTH_JS, _USER_AGENT

        pw = await async_playwright().start()
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        ctx = await browser.new_context(
            user_agent=_USER_AGENT,
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
        )
        await ctx.add_init_script(_STEALTH_JS)
        return pw, browser, ctx

    async def _fetch_browser(
        self,
        url: str,
        config: StateScraperConfig,
        *,
        eo_mode: bool = False,
    ) -> list[dict] | None:
        """Fetch items using Playwright headless browser with stealth."""
        if importlib.util.find_spec("playwright") is None:
            logger.error(
                "playwright not installed — cannot scrape %s", config.state_abbr,
            )
            return None

        feed_api = (
            config.eo_feed_api_path if eo_mode else config.feed_api_path
        )
        if feed_api:
            return await self._fetch_browser_xml_api(
                url, config, feed_api, eo_mode=eo_mode,
            )

        pw = browser = ctx = None
        try:
            pw, browser, ctx = await self._launch_stealth_browser()
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(10000)
            html = await page.content()
        except Exception:
            logger.exception(
                "Playwright failed for %s (%s)", config.state_abbr, url,
            )
            return None
        finally:
            if browser:
                await browser.close()
            if pw:
                await pw.stop()

        soup = BeautifulSoup(html, "lxml")

        if eo_mode:
            item_sel = config.eo_item_selector or config.item_selector
            title_sel = config.eo_title_selector or config.title_selector
            date_sel = config.eo_date_selector or config.date_selector
            url_sel = config.eo_url_selector or config.url_selector
            dt_fmt = config.eo_date_format or config.date_format
        else:
            item_sel = config.item_selector
            title_sel = config.title_selector
            date_sel = config.date_selector
            url_sel = config.url_selector
            dt_fmt = config.date_format

        elements = soup.select(item_sel)
        if not elements:
            return None

        items: list[dict] = []
        base = f"https://{config.base_domain}"

        for el in elements:
            a_tag = el.select_one(url_sel)
            if not a_tag or not a_tag.get("href"):
                if el.name == "a" and el.get("href"):
                    a_tag = el
                else:
                    continue

            title_el = el.select_one(title_sel)
            date_el = el.select_one(date_sel)

            title = (
                title_el.get_text(strip=True) if title_el
                else a_tag.get_text(strip=True)
            )
            date_text = _extract_date_text(date_el)
            href = a_tag["href"]

            if not title:
                continue

            full_url = href if href.startswith("http") else urljoin(base, href)
            slug = _slug_from_url(href)

            parsed_date = _parse_press_date(date_text, dt_fmt)

            item: dict = {
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
            }
            if eo_mode:
                item["classification"] = "executive_order"
            items.append(item)

        return items if items else None

    async def _fetch_browser_xml_api(
        self,
        landing_url: str,
        config: StateScraperConfig,
        api_path: str,
        *,
        eo_mode: bool = False,
    ) -> list[dict] | None:
        """Load a landing page via stealth browser, then fetch an XML REST
        API from within the page context (bypasses WAF cookie gates)."""
        pw = browser = ctx = None
        try:
            pw, browser, ctx = await self._launch_stealth_browser()
            page = await ctx.new_page()
            await page.goto(
                landing_url, wait_until="domcontentloaded", timeout=30000,
            )
            await page.wait_for_timeout(5000)

            xml_text: str = await page.evaluate(
                """async (apiPath) => {
                    const resp = await fetch(apiPath);
                    if (!resp.ok) return '';
                    return await resp.text();
                }""",
                api_path,
            )
            if not xml_text:
                logger.warning(
                    "Empty XML API response for %s from %s",
                    config.state_abbr, api_path,
                )
                return None
        except Exception:
            logger.exception(
                "Playwright XML-API fetch failed for %s (%s)",
                config.state_abbr, api_path,
            )
            return None
        finally:
            if browser:
                await browser.close()
            if pw:
                await pw.stop()

        return self._parse_mn_xml(xml_text, config, eo_mode=eo_mode)

    def _parse_mn_xml(
        self,
        xml_text: str,
        config: StateScraperConfig,
        *,
        eo_mode: bool = False,
    ) -> list[dict] | None:
        """Parse the MN.gov Tridion CMS XML feed into standard item dicts."""
        soup = BeautifulSoup(xml_text, "lxml-xml")
        list_items = soup.find_all("list")
        if not list_items:
            return None

        base = f"https://{config.base_domain}"
        detail_page = (
            config.eo_index_url if eo_mode else config.index_url_pattern
        )

        items: list[dict] = []
        for el in list_items:
            raw_title_tag = el.find("title")
            short_desc_tag = el.find("ShortDescription")
            date_tag = el.find("Date")
            url_tag = el.find("url")

            if not raw_title_tag:
                continue
            raw_title = raw_title_tag.text.strip()
            title = re.sub(r"^\d{1,2}\.\d{1,2}\.\d{2,4}\s+", "", raw_title)
            if not title:
                continue

            parsed_date: datetime | None = None
            date_text = ""
            if date_tag:
                date_text = date_tag.text.strip()
                try:
                    parsed_date = datetime.fromisoformat(
                        date_text.replace("Z", "+00:00"),
                    )
                except ValueError:
                    pass

            tcm_id = ""
            if url_tag:
                url_raw = url_tag.text.strip()
                tcm_match = re.search(
                    r'destination="tcm:(\d+-\d+)"', url_raw,
                )
                if tcm_match:
                    tcm_id = tcm_match.group(1)

            if tcm_id and detail_page:
                full_url = f"{detail_page}?id={tcm_id}"
            else:
                full_url = detail_page or base

            slug = tcm_id or _slug_from_url(full_url)

            item: dict = {
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
            }
            if short_desc_tag:
                item["description"] = short_desc_tag.text.strip()
            if eo_mode:
                item["classification"] = "executive_order"
            items.append(item)

        return items if items else None

    async def _persist_items(
        self,
        client: httpx.AsyncClient,
        items: list[dict],
        config: StateScraperConfig,
        jurisdiction_id: int,
        source_name: str,
    ) -> list[dict]:
        results: list[dict] = []

        for item in items:
            slug = item["slug"]
            title = item["title"]
            url = item["url"]
            parsed_date = item["parsed_date"]
            summary = item.get("summary") or None

            classification = item.get("classification") or _classify(title, url)

            try:
                async with async_session() as db:
                    if classification == "executive_order":
                        clean_title, order_number = normalize_eo_title(title, url)
                        sid = f"gov_scraper:{config.state_abbr}:eo:{slug}"
                        existing = await db.execute(
                            select(ExecutiveOrder.id)
                            .where(ExecutiveOrder.source_id == sid)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue

                        governor_label = config.governor_for_date(
                            parsed_date.date() if parsed_date else date.today(),
                        )
                        db.add(ExecutiveOrder(
                            jurisdiction_id=jurisdiction_id,
                            source_id=sid,
                            order_number=order_number,
                            title=clean_title[:2000],
                            summary=summary[:2000] if summary else None,
                            signing_date=parsed_date,
                            status="signed",
                            full_text_url=url,
                            governor_label=governor_label,
                        ))
                        await db.commit()
                        results.append({
                            "type": "executive_order",
                            "state": config.state_abbr,
                            "title": clean_title[:80],
                        })

                    elif classification == "guidance":
                        sid = f"gov_scraper:{config.state_abbr}:guid:{slug}"
                        existing = await db.execute(
                            select(GuidanceDocument.id)
                            .where(GuidanceDocument.source_id == sid)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue

                        db.add(GuidanceDocument(
                            jurisdiction_id=jurisdiction_id,
                            source_id=sid,
                            agency=f"{config.state_abbr} Governor's Office",
                            title=title[:2000],
                            summary=summary[:2000] if summary else None,
                            category=classify_guidance_category(title, url),
                            effective_date=parsed_date,
                            source_url=url,
                            status="active",
                        ))
                        await db.commit()
                        results.append({
                            "type": "guidance",
                            "state": config.state_abbr,
                            "title": title[:80],
                        })

                    else:
                        sid = f"gov_scraper:{config.state_abbr}:{slug}"
                        existing = await db.execute(
                            select(PressEvent.id)
                            .where(PressEvent.source_id == sid)
                            .limit(1),
                        )
                        if existing.scalar_one_or_none() is not None:
                            continue

                        governor_label = config.governor_for_date(
                            parsed_date.date() if parsed_date else date.today(),
                        )
                        db.add(PressEvent(
                            jurisdiction_id=jurisdiction_id,
                            source_id=sid,
                            source=f"{config.state_abbr} Governor Press Office",
                            event_type="state_press",
                            title=title[:2000],
                            summary=summary[:2000] if summary else None,
                            published_at=parsed_date,
                            url=url,
                            governor_label=governor_label,
                        ))
                        await db.commit()
                        results.append({
                            "type": "press",
                            "state": config.state_abbr,
                            "title": title[:80],
                        })
            except Exception:
                logger.debug(
                    "Skipping duplicate or failed item %s:%s",
                    config.state_abbr, slug,
                )

            await self._check_governor_transition(
                config, title, parsed_date, source_name,
            )

        return results

    async def _check_governor_transition(
        self,
        config: StateScraperConfig,
        title: str,
        parsed_date: datetime | None,
        source_name: str,
    ) -> None:
        """Auto-detect governor changes from press release titles."""
        current = config.current_governor()
        if current.end is None:
            return

        pub_date = parsed_date.date() if parsed_date else date.today()
        if pub_date <= current.end:
            return

        detected = _detect_governor_name(title, current.name)
        if detected is None:
            return

        async with async_session() as db:
            row = await self._get_or_create_status(db, source_name)

            if row.pending_governor_name and row.pending_governor_name.lower() == detected.lower():
                row.pending_governor_count += 1
            else:
                row.pending_governor_name = detected
                row.pending_governor_count = 1

            if row.term_ended_at is None:
                row.term_ended_at = datetime(
                    current.end.year, current.end.month, current.end.day,
                )

            await db.commit()

            if row.pending_governor_count >= GOVERNOR_DETECTION_THRESHOLD:
                await self._broadcast_event("governor_change_detected", {
                    "state": config.state_abbr,
                    "state_name": config.state_name,
                    "detected_name": detected,
                    "count": row.pending_governor_count,
                    "current_governor": current.name,
                    "term_ended": current.end_date,
                })

    async def _full_reconciliation(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
        jurisdiction_id: int,
        source_name: str,
    ) -> list[dict]:
        """Walk ALL pages and insert anything missing."""
        all_results: list[dict] = []

        if config.parse_mode == "rss" and not config.skip_press:
            items = await self._fetch_rss(client, config)
            if items:
                results = await self._persist_items(
                    client, items, config, jurisdiction_id, source_name,
                )
                all_results.extend(results)
        elif config.parse_mode == "browser" and not config.skip_press:
            url = config.index_url_pattern.format(year=date.today().year)
            items = await self._fetch_browser(url, config, eo_mode=False)
            if items:
                results = await self._persist_items(
                    client, items, config, jurisdiction_id, source_name,
                )
                all_results.extend(results)
        elif not config.skip_press:
            current_year_url = config.index_url_pattern.format(year=date.today().year)
            for url in config.year_urls():
                is_historical = url != current_year_url
                items = await self._fetch_and_parse(
                    client, url, config, suppress_alerts=is_historical,
                )
                if items is None:
                    continue
                results = await self._persist_items(
                    client, items, config, jurisdiction_id, source_name,
                )
                all_results.extend(results)

        if config.eo_index_url and not config.skip_eo:
            eo_items = await self._fetch_eo_items(client, config)
            if eo_items:
                results = await self._persist_items(
                    client, eo_items, config, jurisdiction_id, source_name,
                )
                all_results.extend(results)

        logger.info(
            "Reconciliation for %s: %d new records",
            config.state_abbr, len(all_results),
        )
        return all_results

    async def _record_failure(self, source_name: str, reason: str) -> None:
        async with async_session() as db:
            row = await self._get_or_create_status(db, source_name)
            row.consecutive_failures += 1
            row.failure_reason = reason
            row.last_poll_at = datetime.utcnow()

            if row.consecutive_failures >= FAILURE_THRESHOLD and not row.is_broken:
                row.is_broken = True
                row.broken_since = datetime.utcnow()
                await db.commit()
                await self._broadcast_event("scraper_alert", {
                    "source": source_name,
                    "state": source_name.split(":")[-1] if ":" in source_name else "",
                    "reason": reason,
                    "failures": row.consecutive_failures,
                    "broken_since": row.broken_since.isoformat() if row.broken_since else None,
                })
            else:
                await db.commit()

    async def _record_success(self, source_name: str, count: int) -> None:
        async with async_session() as db:
            row = await self._get_or_create_status(db, source_name)
            row.consecutive_failures = 0
            row.failure_reason = None
            row.is_broken = False
            row.broken_since = None
            row.last_poll_at = datetime.utcnow()
            row.last_success_at = datetime.utcnow()
            row.records_fetched = count
            row.status = "idle"
            await db.commit()

    async def _is_currently_broken(self, source_name: str) -> bool:
        async with async_session() as db:
            row = await self._get_or_create_status(db, source_name)
            return row.is_broken

    @staticmethod
    async def _get_or_create_status(db, source_name: str) -> DataSourceStatus:
        result = await db.execute(
            select(DataSourceStatus)
            .where(DataSourceStatus.source_name == source_name),
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = DataSourceStatus(source_name=source_name)
            db.add(row)
            await db.flush()
        return row

    @staticmethod
    async def _get_jurisdiction_id(state_abbr: str) -> int | None:
        async with async_session() as session:
            result = await session.execute(
                select(Jurisdiction.id)
                .where(Jurisdiction.abbreviation == state_abbr),
            )
            row = result.scalar_one_or_none()
            return row

    _feed_dead_notified: set[str] = set()

    async def _broadcast_feed_dead(
        self,
        config: StateScraperConfig,
        feed_url: str,
        reason: str,
    ) -> None:
        """Broadcast a feed_dead alert once per process lifetime per state."""
        if config.state_abbr in self._feed_dead_notified:
            return
        self._feed_dead_notified.add(config.state_abbr)
        await self._broadcast_event("feed_dead", {
            "state": config.state_abbr,
            "state_name": config.state_name,
            "feed_url": feed_url,
            "parse_mode": config.parse_mode,
            "reason": reason,
        })

    @staticmethod
    async def _broadcast_event(event_type: str, data: dict) -> None:
        try:
            payload = json.dumps({"type": event_type, **data})
            async with aioredis.from_url(settings.redis_url) as client:
                await client.publish("govdashboard:ws", payload)
        except Exception:
            logger.warning("Failed to broadcast %s", event_type, exc_info=True)


class GovernorReconWorker(BaseWorker):
    """Monthly full reconciliation across all configured governor sites."""

    def get_source_name(self) -> str:
        return "governor_recon"

    async def get_schedule(self) -> str:
        return "interval_days=30"

    async def poll(self) -> list[dict]:
        if not STATE_PACK_AVAILABLE:
            logger.debug("governor_recon: state-pack not installed, skipping")
            return []

        results: list[dict] = []
        scraper = GovernorScraperWorker()

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers=_GOVERNOR_HTTP_HEADERS,
        ) as client:
            for abbr, config in STATE_CONFIGS.items():
                if config.skip:
                    continue
                try:
                    jid = await scraper._get_jurisdiction_id(abbr)
                    if jid is None:
                        continue
                    source_name = f"governor_scraper:{abbr}"
                    recon = await scraper._full_reconciliation(
                        client, config, jid, source_name,
                    )
                    results.extend(recon)
                except Exception:
                    logger.exception("Reconciliation failed for %s", abbr)

        return results
