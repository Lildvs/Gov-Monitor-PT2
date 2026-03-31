"""Governor press office scraper -- HTML-based, site-specific.

Polls governor newsroom pages for press releases, executive orders, and guidance
documents. Implements top-down diff (new-first) polling, break detection with
self-healing reconciliation, and governor transition auto-detection from titles.
"""

from __future__ import annotations

import asyncio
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
from time import mktime

from app.config import settings
from app.database import async_session
from app.models.data_source import DataSourceStatus
from app.models.executive_order import ExecutiveOrder
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker
from app.workers.governor_configs import STATE_CONFIGS, StateScraperConfig

logger = logging.getLogger(__name__)

FAILURE_THRESHOLD = 3
GOVERNOR_DETECTION_THRESHOLD = 3
DAYS_BEFORE_MANUAL_ALERT = 30
TERM_WARNING_DAYS = 60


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


def _detect_governor_name(title: str, known_name: str) -> str | None:
    """Return a new governor's last name if the title references someone else."""
    patterns = [
        r"Governor\s+(\w+)",
        r"Gov\.\s+(\w+)",
        r"Gov\s+(\w+)",
    ]
    known_last = known_name.split()[-1].lower()
    for pat in patterns:
        match = re.search(pat, title, re.IGNORECASE)
        if match:
            detected = match.group(1)
            if detected.lower() != known_last:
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
            headers={"User-Agent": "GovDashboard/1.0"},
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

    async def _fetch_and_parse(
        self,
        client: httpx.AsyncClient,
        url: str,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Fetch a page and parse items. Returns None on failure (zero items)."""
        try:
            await asyncio.sleep(config.crawl_delay)
            resp = await client.get(url)
            if resp.status_code != 200:
                logger.warning(
                    "HTTP %d for %s (%s)", resp.status_code, config.state_abbr, url,
                )
                return None
        except httpx.HTTPError:
            logger.warning("HTTP error fetching %s", url)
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
            date_text = date_el.get_text(strip=True) if date_el else ""
            href = a_tag["href"]

            if not title:
                continue

            full_url = urljoin(base, href)
            slug = _slug_from_url(href)

            parsed_date: datetime | None = None
            if date_text:
                try:
                    parsed_date = datetime.strptime(date_text, config.date_format)
                except ValueError:
                    pass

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
        """Dispatch to the appropriate fetch method based on parse_mode."""
        mode = config.parse_mode
        if mode == "rss":
            return await self._fetch_rss(client, config)
        if mode == "browser":
            url = config.index_url_pattern.format(year=date.today().year)
            return await self._fetch_browser(url, config, eo_mode=False)
        url = config.index_url_pattern.format(year=date.today().year)
        return await self._fetch_and_parse(client, url, config)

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
            if resp.status_code != 200:
                logger.warning(
                    "RSS HTTP %d for %s", resp.status_code, config.state_abbr,
                )
                return None
        except httpx.HTTPError:
            logger.warning("RSS HTTP error for %s", config.state_abbr)
            return None

        feed = feedparser.parse(resp.text)
        if not feed.entries:
            return None

        items: list[dict] = []
        for entry in feed.entries:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            if not title or not link:
                continue

            slug = _slug_from_url(link)
            parsed_date: datetime | None = None
            date_text = ""

            if hasattr(entry, "published_parsed") and entry.published_parsed:
                parsed_date = datetime.fromtimestamp(mktime(entry.published_parsed))
                date_text = entry.get("published", "")
            elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
                parsed_date = datetime.fromtimestamp(mktime(entry.updated_parsed))
                date_text = entry.get("updated", "")

            items.append({
                "title": title,
                "url": link,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
            })

        return items if items else None

    async def _fetch_eo_items(
        self,
        client: httpx.AsyncClient,
        config: StateScraperConfig,
    ) -> list[dict] | None:
        """Dispatch to the appropriate EO fetch method based on eo_parse_mode."""
        mode = config.eo_parse_mode or "html"
        if mode == "html":
            return await self._fetch_eo_html(client, config)
        if mode == "aspnet_form":
            return await self._fetch_aspnet_form(client, config)
        if mode == "coldfusion_url":
            return await self._fetch_coldfusion_url(client, config)
        if mode == "contentdm":
            return await self._fetch_contentdm(client, config)
        if mode == "browser":
            url = config.eo_index_url
            if not url:
                return None
            return await self._fetch_browser(url, config, eo_mode=True)
        logger.warning(
            "Unknown eo_parse_mode %s for %s", mode, config.state_abbr,
        )
        return None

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
            date_text = date_el.get_text(strip=True) if date_el else ""
            href = a_tag["href"]

            if not title:
                continue

            full_url = href if href.startswith("http") else urljoin(base, href)
            slug = _slug_from_url(href)

            parsed_date: datetime | None = None
            if date_text and dt_fmt:
                try:
                    parsed_date = datetime.strptime(date_text, dt_fmt)
                except ValueError:
                    pass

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

            parsed_date: datetime | None = None
            if date_text:
                dt_fmt = config.eo_date_format or "%m/%d/%y"
                try:
                    parsed_date = datetime.strptime(date_text.strip(), dt_fmt)
                except ValueError:
                    pass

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

            parsed_date: datetime | None = None
            if date_text:
                dt_fmt = config.eo_date_format or "%m/%d/%Y"
                try:
                    parsed_date = datetime.strptime(date_text.strip(), dt_fmt)
                except ValueError:
                    pass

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

            parsed_date: datetime | None = None
            if date_text:
                for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%Y"):
                    try:
                        parsed_date = datetime.strptime(date_text, fmt)
                        break
                    except ValueError:
                        continue

            items.append({
                "title": title,
                "url": full_url,
                "slug": slug,
                "date_text": date_text,
                "parsed_date": parsed_date,
                "classification": "executive_order",
            })

        return items if items else None

    async def _fetch_browser(
        self,
        url: str,
        config: StateScraperConfig,
        *,
        eo_mode: bool = False,
    ) -> list[dict] | None:
        """Fetch items using Playwright headless browser (MN pattern)."""
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            logger.error(
                "playwright not installed — cannot scrape %s", config.state_abbr,
            )
            return None

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.goto(url, wait_until="networkidle", timeout=60000)
                html = await page.content()
                await browser.close()
        except Exception:
            logger.exception(
                "Playwright failed for %s (%s)", config.state_abbr, url,
            )
            return None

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
            date_text = date_el.get_text(strip=True) if date_el else ""
            href = a_tag["href"]

            if not title:
                continue

            full_url = href if href.startswith("http") else urljoin(base, href)
            slug = _slug_from_url(href)

            parsed_date: datetime | None = None
            if date_text and dt_fmt:
                try:
                    parsed_date = datetime.strptime(date_text, dt_fmt)
                except ValueError:
                    pass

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

            classification = item.get("classification") or _classify(title, url)

            try:
                async with async_session() as db:
                    if classification == "executive_order":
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
                            title=title[:2000],
                            summary=None,
                            signing_date=parsed_date,
                            status="signed",
                            full_text_url=url,
                            governor_label=governor_label,
                        ))
                        await db.commit()
                        results.append({
                            "type": "executive_order",
                            "state": config.state_abbr,
                            "title": title[:80],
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
                            summary=None,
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
                            summary=None,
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
            for url in config.year_urls():
                items = await self._fetch_and_parse(client, url, config)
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
        results: list[dict] = []
        scraper = GovernorScraperWorker()

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers={"User-Agent": "GovDashboard/1.0"},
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
