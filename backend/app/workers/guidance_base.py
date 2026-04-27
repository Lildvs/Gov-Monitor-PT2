"""Shared base for federal guidance/press workers (Phase B).

Centralizes per-host crawl-delay enforcement, exponential backoff, persistence
dispatch (``guidance_documents`` vs ``press_events``), bootstrap windows, and
PDF text extraction. Subclasses implement ``_collect_records`` returning a list
of normalized record dicts; the base orchestrates HTTP, retry, and DB writes.

Per-host token buckets are stored at module scope so multiple subclasses that
target the same host (e.g. all DOJ workers under ``justice.gov``) share a
single crawl-delay budget and cannot accidentally exceed it in aggregate.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
import time
from abc import abstractmethod
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select

from app.database import async_session
from app.models.guidance_document import GuidanceDocument
from app.models.jurisdiction import Jurisdiction
from app.models.organization import Organization
from app.models.press_event import PressEvent
from app.workers.base import BaseWorker

logger = logging.getLogger(__name__)


# CISA's WAF (and likely others) gate access on a robots-conventional bot UA
# of the form ``Name/Version (+contact-url)``; a plain ``Name/Version`` or a
# spoofed Chrome UA both return HTTP 403 against
# ``https://www.cisa.gov/cybersecurity-advisories/all.xml``. Identify
# ourselves honestly with a contact reference so any concerned site operator
# can reach the project.
USER_AGENT = (
    "GovDashboardUSOnly/1.0 "
    "(+https://github.com/Lildvs/Gov-Monitor-PT2)"
)
BOOTSTRAP_DAYS = 365
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_INITIAL_BACKOFF = 60.0
DEFAULT_MAX_BACKOFF = 900.0
DEFAULT_PDF_CHARS = 500
DEFAULT_PDF_PAGES = 3
DEFAULT_RENDER_TIMEOUT_MS = 30_000
DEFAULT_RENDER_WAIT_UNTIL = "networkidle"
# When a worker enables rendered-HTML fetches, this single Playwright
# instance + browser is reused across calls *within* a single worker
# instance. We do NOT share browsers across worker instances because:
#   1. APScheduler creates a fresh worker per job tick — overlap is rare.
#   2. Sharing across asyncio tasks would require additional locking.
# The browser is closed in ``aclose()``.


# ---------------------------------------------------------------------------
# Per-host token bucket (shared across worker instances)
# ---------------------------------------------------------------------------


class _TokenBucket:
    """Single-token bucket enforcing a minimum interval between requests.

    Not a full leaky-bucket — for our crawl-delay use case (min seconds
    between two consecutive GETs against the same host) a simple ``last_at``
    timestamp is sufficient and predictable.
    """

    __slots__ = ("min_interval_s", "_last_at", "_lock")

    def __init__(self, min_interval_s: float) -> None:
        self.min_interval_s = max(0.0, float(min_interval_s))
        self._last_at: float = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_at
            if elapsed < self.min_interval_s:
                await asyncio.sleep(self.min_interval_s - elapsed)
            self._last_at = time.monotonic()


_HOST_BUCKETS: dict[str, _TokenBucket] = {}
_HOST_BUCKETS_LOCK = asyncio.Lock()


async def _get_bucket(host: str, min_interval_s: float) -> _TokenBucket:
    """Return the singleton bucket for a host, creating it on first use.

    The first caller's ``min_interval_s`` wins; subsequent callers may pass
    a smaller value but it is ignored. Subclasses should agree on the most
    conservative crawl-delay for a shared host.
    """
    key = host.lower().strip()
    async with _HOST_BUCKETS_LOCK:
        bucket = _HOST_BUCKETS.get(key)
        if bucket is None:
            bucket = _TokenBucket(min_interval_s)
            _HOST_BUCKETS[key] = bucket
    return bucket


def _host_of(url: str) -> str:
    parsed = urlparse(url)
    return parsed.hostname or url


# ---------------------------------------------------------------------------
# Base worker
# ---------------------------------------------------------------------------


class BaseGuidanceWorker(BaseWorker):
    """Abstract base for guidance/press feed workers.

    Subclasses set the constants below and implement ``_collect_records``;
    the base class provides:
      - ``fetch(url)``: crawl-delay-aware GET with exponential backoff
      - ``poll()``: orchestrates collection + persistence
      - ``_persist_guidance`` / ``_persist_press``: idempotent inserts
      - ``_extract_pdf_text(url)``: optional PDF body capture (lazy import)
      - ``_bootstrap_cutoff()``: ``now() - 365 days`` per Q6
      - ``_extract_external_id``: regex helper
    """

    # Subclass-overridable knobs.
    source_name: str = "guidance_base"
    organization_name: str | None = None
    crawl_delay_s: float = 1.0
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    initial_backoff_s: float = DEFAULT_INITIAL_BACKOFF
    max_backoff_s: float = DEFAULT_MAX_BACKOFF
    request_timeout_s: float = DEFAULT_TIMEOUT
    schedule_minutes: int = 60

    # Render knobs — overridden by JS-rendering subclasses (e.g. FDA).
    # Keeping these as class-level attributes lets seed JSON drive them
    # via parser_config without subclass changes.
    render_timeout_ms: int = DEFAULT_RENDER_TIMEOUT_MS
    render_wait_until: str = DEFAULT_RENDER_WAIT_UNTIL  # 'load' | 'domcontentloaded' | 'networkidle'

    def __init__(self) -> None:
        super().__init__()
        self._client: httpx.AsyncClient | None = None
        # Playwright is lazy-initialized on first ``fetch_rendered`` call
        # so that pure-RSS workers never pay the browser-startup cost.
        self._pw: Any | None = None  # Playwright instance (from .start())
        self._browser: Any | None = None  # Browser instance
        self._browser_context: Any | None = None  # BrowserContext (UA + headers)
        self._render_lock: asyncio.Lock = asyncio.Lock()

    # BaseWorker contract -------------------------------------------------

    def get_source_name(self) -> str:
        return self.source_name

    async def get_schedule(self) -> str:
        return f"every {self.schedule_minutes} minutes"

    async def poll(self) -> list[dict]:
        """Top-level entry: collect records, dispatch persistence."""
        try:
            records = await self._collect_records()
        except Exception:
            logger.exception("%s: _collect_records crashed", self.source_name)
            return []

        if not records:
            return []

        guidance = [r for r in records if r.get("record_type") == "guidance"]
        press = [r for r in records if r.get("record_type") == "press"]

        async with async_session() as db:
            org_map = await self._build_org_map(db, records)
            created_g = await self._persist_guidance(db, guidance, org_map)
            created_p = await self._persist_press(db, press, org_map)
            await db.commit()

        if created_g or created_p:
            logger.info(
                "%s: persisted guidance=%d press=%d (collected=%d)",
                self.source_name,
                created_g,
                created_p,
                len(records),
            )
        return records

    # Hooks ---------------------------------------------------------------

    @abstractmethod
    async def _collect_records(self) -> list[dict]:
        """Subclass: return normalized record dicts.

        Each dict must contain at minimum:
          - ``source_id`` (str, unique within the destination table)
          - ``record_type`` ("guidance" or "press")
          - ``org_name`` (str, used to resolve ``organization_id``)
          - ``title``, ``url``, ``published_at`` (datetime|None)

        Guidance records additionally accept:
          - ``summary``, ``category``, ``document_type``, ``external_id``,
            ``publication_date``, ``effective_date``

        Press records additionally accept:
          - ``summary``, ``source`` (text), ``event_type``
        """
        ...

    # HTTP plumbing -------------------------------------------------------

    async def _client_for_request(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=self.request_timeout_s,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
            )
        return self._client

    async def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        accept_status: tuple[int, ...] = (200,),
    ) -> httpx.Response | None:
        """Crawl-delay-aware HTTP fetch with exponential backoff.

        Returns the ``Response`` on success (status in ``accept_status``) or
        ``None`` after all retries exhausted. Any 4xx (except 408/429) is
        treated as terminal — no point retrying.
        """
        host = _host_of(url)
        bucket = await _get_bucket(host, self.crawl_delay_s)

        backoff = self.initial_backoff_s
        client = await self._client_for_request()

        for attempt in range(1, self.max_attempts + 1):
            await bucket.acquire()
            try:
                resp = await client.request(method, url, headers=headers)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                logger.warning(
                    "%s: fetch attempt %d/%d transport error %s for %s",
                    self.source_name, attempt, self.max_attempts, exc, url,
                )
            else:
                if resp.status_code in accept_status:
                    return resp
                if resp.status_code in (429,) or resp.status_code >= 500 or resp.status_code == 408:
                    logger.warning(
                        "%s: fetch attempt %d/%d HTTP %d for %s; backing off %.0fs",
                        self.source_name, attempt, self.max_attempts,
                        resp.status_code, url, backoff,
                    )
                else:
                    logger.warning(
                        "%s: fetch HTTP %d (terminal) for %s",
                        self.source_name, resp.status_code, url,
                    )
                    return None

            if attempt >= self.max_attempts:
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.max_backoff_s)

        logger.error(
            "%s: giving up on %s after %d attempts",
            self.source_name, url, self.max_attempts,
        )
        return None

    # Headless-browser rendering -----------------------------------------

    async def _ensure_browser(self) -> Any:
        """Lazy-init a single headless Chromium context for this worker.

        Subsequent calls return the cached ``BrowserContext``. The context
        sets the same ``User-Agent`` we use for plain HTTP, so the target
        site sees a consistent identity across both code paths.
        """
        if self._browser_context is not None:
            return self._browser_context
        async with self._render_lock:
            if self._browser_context is not None:
                return self._browser_context
            try:
                from playwright.async_api import async_playwright
            except ImportError:
                logger.error(
                    "%s: playwright not installed; cannot render JS pages",
                    self.source_name,
                )
                raise
            self._pw = await async_playwright().start()
            self._browser = await self._pw.chromium.launch(headless=True)
            self._browser_context = await self._browser.new_context(
                user_agent=USER_AGENT,
                # Match plain-HTTP client semantics. Disabling JS would
                # defeat the point of this method.
                java_script_enabled=True,
            )
            logger.info(
                "%s: launched headless chromium for rendered fetches",
                self.source_name,
            )
            return self._browser_context

    async def fetch_rendered(
        self,
        url: str,
        *,
        wait_for_selector: str | None = None,
        wait_until: str | None = None,
        timeout_ms: int | None = None,
    ) -> str | None:
        """Fetch ``url`` with a headless browser and return the rendered HTML.

        Honors the same per-host crawl-delay token bucket as ``fetch()``;
        does NOT participate in the HTTP-status backoff retry loop because
        Playwright's failure modes are different (timeouts on selector wait,
        navigation aborts). On any error, returns ``None`` after logging.

        Args:
          wait_for_selector: optional CSS selector to wait on after
            ``page.goto`` returns (covers the case where ``networkidle``
            triggers before the JS-rendered content actually appears).
          wait_until: Playwright ``goto`` ``wait_until`` value
            ('load' | 'domcontentloaded' | 'networkidle'). Defaults to the
            class-level ``render_wait_until``.
          timeout_ms: navigation + wait timeout. Defaults to class-level
            ``render_timeout_ms``.
        """
        host = _host_of(url)
        bucket = await _get_bucket(host, self.crawl_delay_s)

        try:
            ctx = await self._ensure_browser()
        except Exception as exc:
            logger.warning("fetch_rendered failed: %s", exc)
            return None

        wait_until = wait_until or self.render_wait_until
        timeout_ms = timeout_ms or self.render_timeout_ms

        await bucket.acquire()
        page = None
        try:
            page = await ctx.new_page()
            await page.goto(url, wait_until=wait_until, timeout=timeout_ms)
            if wait_for_selector:
                await page.wait_for_selector(wait_for_selector, timeout=timeout_ms)
            return await page.content()
        except Exception as exc:
            logger.warning(
                "%s: fetch_rendered failed for %s: %s",
                self.source_name, url, exc,
            )
            return None
        finally:
            if page is not None:
                try:
                    await page.close()
                except Exception as exc:
                    logger.debug("page close failed: %s", exc)

    # Helpers -------------------------------------------------------------

    @staticmethod
    def _bootstrap_cutoff(days: int = BOOTSTRAP_DAYS) -> datetime:
        """``now() - days`` (naive UTC) per Q6 (default: 365 days)."""
        return datetime.utcnow() - timedelta(days=days)

    @staticmethod
    def _extract_external_id(text: str | None, pattern: str | re.Pattern[str]) -> str | None:
        """Apply a regex to text and return the first capture group, or None."""
        if not text:
            return None
        rx = re.compile(pattern) if isinstance(pattern, str) else pattern
        m = rx.search(text)
        if not m:
            return None
        if m.groups():
            return m.group(1)
        return m.group(0)

    async def _extract_pdf_text(
        self,
        url: str,
        *,
        max_chars: int = DEFAULT_PDF_CHARS,
        max_pages: int = DEFAULT_PDF_PAGES,
    ) -> str | None:
        """Fetch ``url`` and extract first ``max_chars`` of text via pdfplumber.

        Per user directive: extract first 3 pages or paragraphs if there is
        only one page. Returns ``None`` if pdfplumber unavailable or any
        error occurs (logged at warning).
        """
        resp = await self.fetch(url)
        if resp is None:
            return None
        try:
            import pdfplumber
        except ImportError:
            logger.warning(
                "%s: pdfplumber not installed; cannot extract PDF text from %s",
                self.source_name, url,
            )
            return None

        try:
            with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
                pages = pdf.pages
                if not pages:
                    return None
                # Single-page docs: try first 3 paragraphs (fallback to char cap).
                if len(pages) == 1:
                    text = pages[0].extract_text() or ""
                    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
                    if paras:
                        joined = "\n\n".join(paras[:3])
                        return joined[:max_chars * 3] if joined else None
                    return text[:max_chars] or None
                # Multi-page: concat first ``max_pages`` then truncate.
                buf: list[str] = []
                for p in pages[:max_pages]:
                    chunk = p.extract_text() or ""
                    if chunk:
                        buf.append(chunk)
                        if sum(len(x) for x in buf) >= max_chars:
                            break
                joined = "\n\n".join(buf).strip()
                return joined[:max_chars] or None
        except Exception as exc:  # pdfplumber raises broad exceptions
            logger.warning(
                "%s: pdfplumber failed on %s: %s", self.source_name, url, exc,
            )
            return None

    # Persistence ---------------------------------------------------------

    async def _has_any_with_prefix(self, source_id_prefix: str) -> bool:
        """Return True if at least one ``GuidanceDocument`` source_id starts with prefix.

        Used by two-stage workers (e.g. IRS IRB) to skip expensive drill-down
        for already-seen parent containers. Opens its own short-lived session.
        """
        async with async_session() as db:
            row = await db.execute(
                select(GuidanceDocument.id).where(
                    GuidanceDocument.source_id.like(f"{source_id_prefix}%"),
                ).limit(1),
            )
            return row.scalar_one_or_none() is not None

    async def _build_org_map(
        self, db, records: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Resolve ``org_name`` -> ``organization.id`` for all referenced names."""
        names = {r.get("org_name") for r in records if r.get("org_name")}
        if not names:
            return {}
        rows = await db.execute(
            select(Organization.id, Organization.name).where(
                Organization.name.in_(names),
            )
        )
        return {name: oid for oid, name in rows.all()}

    async def _persist_guidance(
        self,
        db,
        records: list[dict[str, Any]],
        org_map: dict[str, int],
    ) -> int:
        if not records:
            return 0

        fed = await db.execute(
            select(Jurisdiction.id).where(Jurisdiction.abbreviation == "US"),
        )
        federal_id = fed.scalar_one_or_none()
        if federal_id is None:
            logger.error(
                "%s: no Jurisdiction abbreviation='US'; %d guidance records dropped",
                self.source_name, len(records),
            )
            return 0

        existing = await db.execute(
            select(GuidanceDocument.source_id).where(
                GuidanceDocument.source_id.in_([r["source_id"] for r in records])
            )
        )
        existing_ids = set(existing.scalars().all())

        created = 0
        for rec in records:
            sid = rec["source_id"]
            if sid in existing_ids:
                continue
            doc = GuidanceDocument(
                source_id=sid,
                external_id=rec.get("external_id"),
                jurisdiction_id=federal_id,
                organization_id=org_map.get(rec.get("org_name") or ""),
                agency=rec.get("org_name") or self.organization_name or "Federal",
                title=rec.get("title") or "",
                summary=rec.get("summary"),
                category=rec.get("category"),
                document_type=rec.get("document_type"),
                publication_date=rec.get("publication_date") or rec.get("published_at"),
                effective_date=rec.get("effective_date"),
                source_url=rec.get("url"),
            )
            db.add(doc)
            existing_ids.add(sid)
            created += 1
        return created

    async def _persist_press(
        self,
        db,
        records: list[dict[str, Any]],
        org_map: dict[str, int],
    ) -> int:
        if not records:
            return 0

        existing = await db.execute(
            select(PressEvent.source_id).where(
                PressEvent.source_id.in_([r["source_id"] for r in records])
            )
        )
        existing_ids = set(existing.scalars().all())

        created = 0
        for rec in records:
            sid = rec["source_id"]
            if sid in existing_ids:
                continue
            press = PressEvent(
                source_id=sid,
                organization_id=org_map.get(rec.get("org_name") or ""),
                title=rec.get("title") or "",
                summary=rec.get("summary"),
                url=rec.get("url"),
                published_at=rec.get("published_at"),
                source=rec.get("source") or rec.get("org_name"),
                event_type=rec.get("event_type"),
            )
            db.add(press)
            existing_ids.add(sid)
            created += 1
        return created

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
        # Shut down Playwright resources in reverse-init order. Each step
        # is best-effort; a failure here must not mask the original poll
        # outcome.
        if self._browser_context is not None:
            try:
                await self._browser_context.close()
            except Exception:
                logger.debug("%s: browser_context close error", self.source_name, exc_info=True)
            self._browser_context = None
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                logger.debug("%s: browser close error", self.source_name, exc_info=True)
            self._browser = None
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                logger.debug("%s: playwright stop error", self.source_name, exc_info=True)
            self._pw = None
