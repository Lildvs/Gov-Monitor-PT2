"""Reusable stealth browser utility for WAF-blocked government sites.

Provides a standalone StealthBrowser class that any worker can use to fetch
HTML from sites that block automated HTTP requests.  Includes:

  - Per-request Playwright launch with anti-detection (stealth JS)
  - Memory guard (soft limit 2.0 GB, hard limit 2.5 GB)
  - robots.txt compliance with 24-hour TTL cache
  - Xvfb headed-mode fallback for advanced WAFs
  - Per-domain rate limiting (configurable, default 30 s)
  - Concurrency limiter (max 2 simultaneous browsers)
  - Auto-escalation: httpx -> headless -> headed -> alert
"""

from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import warnings

import httpx
import redis.asyncio as aioredis
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from app.config import settings

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

logger = logging.getLogger(__name__)

_BROWSER_SEMAPHORE = asyncio.Semaphore(2)

_STEALTH_JS = """
    // --- Basic patches (navigator properties) ---
    delete navigator.__proto__.webdriver;
    Object.defineProperty(navigator, 'webdriver', {get: () => false});
    Object.defineProperty(navigator, 'plugins', {get: () => [
        {name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer'},
        {name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai'},
        {name: 'Native Client', filename: 'internal-nacl-plugin'},
    ]});
    Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
    window.chrome = {runtime: {}, csi: function(){}, loadTimes: function(){}};
    const origQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (params) => (
        params.name === 'notifications'
            ? Promise.resolve({state: Notification.permission})
            : origQuery(params)
    );

    // --- WebGL renderer override ---
    const getParameter = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function(param) {
        if (param === 37445) return 'Google Inc. (Intel)';
        if (param === 37446) return 'ANGLE (Intel, Mesa Intel(R) UHD Graphics 630, OpenGL 4.6)';
        return getParameter.call(this, param);
    };
    const getParameter2 = WebGL2RenderingContext.prototype.getParameter;
    WebGL2RenderingContext.prototype.getParameter = function(param) {
        if (param === 37445) return 'Google Inc. (Intel)';
        if (param === 37446) return 'ANGLE (Intel, Mesa Intel(R) UHD Graphics 630, OpenGL 4.6)';
        return getParameter2.call(this, param);
    };

    // --- Canvas fingerprint noise ---
    const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function(type) {
        const ctx = this.getContext('2d');
        if (ctx) {
            const imgData = ctx.getImageData(0, 0, Math.min(this.width, 2), Math.min(this.height, 2));
            for (let i = 0; i < imgData.data.length; i += 4) {
                imgData.data[i] ^= 1;
            }
            ctx.putImageData(imgData, 0, 0);
        }
        return origToDataURL.call(this, type);
    };

    // --- CDP property cleanup ---
    for (const key of Object.keys(window)) {
        if (key.startsWith('cdc_') || key.startsWith('__cdc_')) {
            delete window[key];
        }
    }
"""

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/145.0.7632.6 Safari/537.36"
)


@dataclass
class ScrapeSelectors:
    """CSS selectors used to extract items from a fetched page."""
    item: str
    title: str
    date: str
    url: str = ""


@dataclass
class _RobotsCacheEntry:
    parser: RobotFileParser
    fetched_at: float


@dataclass
class FetchResult:
    """Result returned by StealthBrowser.fetch()."""
    html: str | None = None
    soup: BeautifulSoup | None = None
    method: str = "none"
    success: bool = False
    error: str | None = None


class StealthBrowser:
    """Standalone stealth browser utility for bypassing WAFs on .gov sites."""

    _robots_cache: dict[str, _RobotsCacheEntry] = {}
    _domain_last_request: dict[str, float] = {}
    _ROBOTS_TTL = 86400  # 24 hours
    _DOMAIN_INTERVAL = 30.0  # seconds between requests to same domain
    _MEM_SOFT_LIMIT_MB = 2048  # 2.0 GB -- log warning, allow
    _MEM_HARD_LIMIT_MB = 2560  # 2.5 GB -- refuse launch

    @classmethod
    async def fetch(
        cls,
        url: str,
        *,
        selectors: ScrapeSelectors | None = None,
        browser_only: bool = False,
        timeout_ms: int = 30_000,
        wait_after_load_ms: int = 8_000,
    ) -> FetchResult:
        """Fetch a page, with auto-escalation: httpx -> headless -> headed.

        Args:
            url: Target URL.
            selectors: Optional CSS selectors (unused by fetch itself but stored
                       on the result for caller convenience).
            browser_only: Skip the httpx attempt and go straight to browser.
            timeout_ms: Playwright navigation timeout.
            wait_after_load_ms: Extra wait after DOM content loaded.

        Returns:
            FetchResult with html/soup and metadata.
        """
        if not await cls._robots_allowed(url):
            logger.info("robots.txt disallows %s — skipping", url)
            return FetchResult(error="robots.txt disallows this URL")

        await cls._rate_limit(url)

        if not browser_only:
            result = await cls._try_httpx(url)
            if result.success:
                return result

        result = await cls._try_browser(url, headed=False,
                                        timeout_ms=timeout_ms,
                                        wait_after_load_ms=wait_after_load_ms)
        if result.success:
            return result

        if cls._xvfb_available():
            logger.info("Headless blocked for %s — trying Xvfb headed mode", url)
            await cls._rate_limit(url)
            result = await cls._try_browser(url, headed=True,
                                            timeout_ms=timeout_ms,
                                            wait_after_load_ms=wait_after_load_ms)
            if result.success:
                return result

        result.error = result.error or "All fetch methods failed"
        return result

    @classmethod
    async def fetch_and_alert(
        cls,
        url: str,
        *,
        source_name: str = "",
        selectors: ScrapeSelectors | None = None,
        browser_only: bool = False,
        timeout_ms: int = 30_000,
        wait_after_load_ms: int = 8_000,
    ) -> FetchResult:
        """Like fetch() but broadcasts a feed_dead alert on total failure."""
        result = await cls.fetch(
            url,
            selectors=selectors,
            browser_only=browser_only,
            timeout_ms=timeout_ms,
            wait_after_load_ms=wait_after_load_ms,
        )
        if not result.success:
            await cls._broadcast_feed_dead(url, source_name, result.error or "unknown")
        return result

    # ------------------------------------------------------------------
    # httpx attempt
    # ------------------------------------------------------------------

    @classmethod
    async def _try_httpx(cls, url: str) -> FetchResult:
        try:
            async with httpx.AsyncClient(
                timeout=30.0,
                follow_redirects=True,
                headers={"User-Agent": _USER_AGENT},
            ) as client:
                resp = await client.get(url)
                if resp.status_code == 403:
                    return FetchResult(method="httpx", error="HTTP 403")
                resp.raise_for_status()
                html = resp.text
                if not html or len(html) < 200:
                    return FetchResult(method="httpx", error="Empty or minimal response")
                soup = BeautifulSoup(html, "lxml")
                return FetchResult(html=html, soup=soup, method="httpx", success=True)
        except httpx.HTTPError as exc:
            return FetchResult(method="httpx", error=f"httpx error: {type(exc).__name__}")

    # ------------------------------------------------------------------
    # Playwright browser attempt
    # ------------------------------------------------------------------

    @classmethod
    async def _try_browser(
        cls,
        url: str,
        *,
        headed: bool = False,
        timeout_ms: int = 30_000,
        wait_after_load_ms: int = 8_000,
    ) -> FetchResult:
        if not cls._check_memory():
            return FetchResult(
                method="browser_headed" if headed else "browser_headless",
                error="Memory limit exceeded — browser launch refused",
            )

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return FetchResult(method="browser", error="playwright not installed")

        method = "browser_headed" if headed else "browser_headless"
        launch_env: dict[str, str] | None = None
        if headed:
            display = await cls._ensure_xvfb()
            if display is None:
                return FetchResult(
                    method=method,
                    error="Headed mode requested but no X server / Xvfb available",
                )
            launch_env = {**os.environ, "DISPLAY": display}

        pw = browser = ctx = None
        try:
            async with _BROWSER_SEMAPHORE:
                pw = await async_playwright().start()
                launch_args = ["--disable-blink-features=AutomationControlled"]
                if headed:
                    launch_args.append("--no-sandbox")

                browser = await pw.chromium.launch(
                    headless=not headed,
                    args=launch_args,
                    env=launch_env,
                )
                ctx = await browser.new_context(
                    user_agent=_USER_AGENT,
                    viewport={"width": 1920, "height": 1080},
                    locale="en-US",
                )
                await ctx.add_init_script(_STEALTH_JS)
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                await page.wait_for_timeout(wait_after_load_ms)
                html = await page.content()

            if not html or len(html) < 200:
                return FetchResult(method=method, error="Browser returned empty page")

            soup = BeautifulSoup(html, "lxml")

            if cls._looks_blocked(html):
                return FetchResult(
                    html=html, soup=soup, method=method,
                    error="Response appears to be a WAF challenge page",
                )

            return FetchResult(html=html, soup=soup, method=method, success=True)

        except Exception as exc:
            logger.warning("Playwright %s failed for %s: %s", method, url, exc)
            return FetchResult(method=method, error=str(exc))
        finally:
            if browser:
                await browser.close()
            if pw:
                await pw.stop()

    # ------------------------------------------------------------------
    # Memory guard
    # ------------------------------------------------------------------

    @classmethod
    def _check_memory(cls) -> bool:
        try:
            import psutil
            proc = psutil.Process()
            rss_mb = proc.memory_info().rss / (1024 * 1024)
            if rss_mb > cls._MEM_HARD_LIMIT_MB:
                logger.error(
                    "Process RSS %.0f MB exceeds hard limit %d MB — refusing browser launch",
                    rss_mb, cls._MEM_HARD_LIMIT_MB,
                )
                return False
            if rss_mb > cls._MEM_SOFT_LIMIT_MB:
                logger.warning(
                    "Process RSS %.0f MB above soft limit %d MB — proceeding cautiously",
                    rss_mb, cls._MEM_SOFT_LIMIT_MB,
                )
        except ImportError:
            logger.info("psutil not installed; memory guard disabled")
        return True

    # ------------------------------------------------------------------
    # robots.txt compliance
    # ------------------------------------------------------------------

    @classmethod
    async def _robots_allowed(cls, url: str) -> bool:
        parsed = urlparse(url)
        domain = f"{parsed.scheme}://{parsed.netloc}"

        cached = cls._robots_cache.get(domain)
        if cached and (time.time() - cached.fetched_at) < cls._ROBOTS_TTL:
            return cached.parser.can_fetch("*", url)

        rp = RobotFileParser()
        robots_url = f"{domain}/robots.txt"
        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                follow_redirects=True,
                headers={"User-Agent": _USER_AGENT},
            ) as client:
                resp = await client.get(robots_url)
            if resp.status_code == 200 and "text" in resp.headers.get("content-type", ""):
                rp.parse(resp.text.splitlines())
            else:
                rp.allow_all = True
        except Exception:
            rp.allow_all = True

        cls._robots_cache[domain] = _RobotsCacheEntry(parser=rp, fetched_at=time.time())
        return rp.can_fetch("*", url)

    # ------------------------------------------------------------------
    # Per-domain rate limiting
    # ------------------------------------------------------------------

    @classmethod
    async def _rate_limit(cls, url: str) -> None:
        domain = urlparse(url).netloc
        last = cls._domain_last_request.get(domain, 0.0)
        elapsed = time.time() - last
        if elapsed < cls._DOMAIN_INTERVAL:
            wait = cls._DOMAIN_INTERVAL - elapsed
            logger.debug("Rate-limiting %s — waiting %.1fs", domain, wait)
            await asyncio.sleep(wait)
        cls._domain_last_request[domain] = time.time()

    # ------------------------------------------------------------------
    # WAF detection heuristics
    # ------------------------------------------------------------------

    @staticmethod
    def _looks_blocked(html: str) -> bool:
        lower = html.lower()
        markers = [
            "access denied",
            "please enable javascript",
            "checking your browser",
            "ray id",
            "cloudflare",
            "shield square",
            "distil_r_captcha",
        ]
        title_block = lower.find("<title>")
        title_end = lower.find("</title>")
        title_text = lower[title_block:title_end] if title_block != -1 and title_end != -1 else ""
        if any(m in title_text for m in ("access denied", "just a moment", "attention required")):
            return True
        body_check = lower[:3000]
        hits = sum(1 for m in markers if m in body_check)
        return hits >= 2

    # ------------------------------------------------------------------
    # Xvfb management (lazy, single shared display per process)
    # ------------------------------------------------------------------

    _xvfb_proc: subprocess.Popen | None = None
    _xvfb_display: str | None = None
    _xvfb_lock: asyncio.Lock | None = None
    _XVFB_DISPLAY_NUM = 99

    @staticmethod
    def _xvfb_available() -> bool:
        return shutil.which("Xvfb") is not None

    @staticmethod
    def _read_xvfb_lock_pid(lock_path: str) -> int | None:
        """Parse the PID written into an Xvfb lock file.

        X11 lock files are 11 bytes: a PID right-padded to 10 chars followed
        by a newline. Returns ``None`` if the file is missing/malformed.
        """
        try:
            with open(lock_path, encoding="ascii") as fh:
                raw = fh.read().strip()
            return int(raw)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        """Cheap liveness check: signal 0 raises if the process is gone."""
        try:
            os.kill(pid, 0)
        except (OSError, ProcessLookupError):
            return False
        return True

    @classmethod
    async def _ensure_xvfb(cls) -> str | None:
        """Lazily start a single Xvfb display for the current process.

        Returns the DISPLAY string (e.g. ":99") on success, or None if Xvfb
        cannot be started.  The Xvfb process is reused across calls and torn
        down by an atexit handler.

        Stale-lock recovery: container crashes / hard kills can leave a
        ``/tmp/.X99-lock`` behind without the corresponding Xvfb process.
        We read the PID out of the lock file and verify it's alive before
        reusing; a dead PID means we delete the lock and spawn a fresh Xvfb.
        Without this check chromium happily launches in headed mode and
        immediately fails with "Missing X server or $DISPLAY".
        """
        if cls._xvfb_display:
            return cls._xvfb_display

        if not cls._xvfb_available():
            logger.error("Xvfb binary not found in PATH; cannot launch headed browser")
            return None

        if cls._xvfb_lock is None:
            cls._xvfb_lock = asyncio.Lock()

        async with cls._xvfb_lock:
            if cls._xvfb_display:
                return cls._xvfb_display

            display = f":{cls._XVFB_DISPLAY_NUM}"
            lock_path = f"/tmp/.X{cls._XVFB_DISPLAY_NUM}-lock"

            if os.path.exists(lock_path):
                lock_pid = cls._read_xvfb_lock_pid(lock_path)
                if lock_pid and cls._pid_alive(lock_pid):
                    logger.info(
                        "Xvfb is already running on %s (pid=%d); reusing",
                        display, lock_pid,
                    )
                    cls._xvfb_display = display
                    return display
                logger.warning(
                    "Stale Xvfb lock %s (pid=%s not alive); removing",
                    lock_path, lock_pid,
                )
                try:
                    os.unlink(lock_path)
                except OSError as exc:
                    logger.error("Could not remove stale Xvfb lock %s: %s", lock_path, exc)
                    return None
                socket_path = f"/tmp/.X11-unix/X{cls._XVFB_DISPLAY_NUM}"
                if os.path.exists(socket_path):
                    try:
                        os.unlink(socket_path)
                    except OSError:
                        pass

            try:
                proc = subprocess.Popen(  # noqa: S603 — controlled args, no shell
                    [
                        "Xvfb", display,
                        "-screen", "0", "1920x1080x24",
                        "-nolisten", "tcp",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError as exc:
                logger.error("Failed to spawn Xvfb: %s", exc)
                return None

            for _ in range(30):
                await asyncio.sleep(0.1)
                if os.path.exists(lock_path):
                    break
                if proc.poll() is not None:
                    logger.error("Xvfb exited prematurely (rc=%s)", proc.returncode)
                    return None
            else:
                logger.error("Xvfb did not create lock file %s in time", lock_path)
                proc.terminate()
                return None

            cls._xvfb_proc = proc
            cls._xvfb_display = display
            atexit.register(cls._teardown_xvfb)
            logger.info("Started Xvfb on %s (pid=%d)", display, proc.pid)
            return display

    @classmethod
    def _teardown_xvfb(cls) -> None:
        proc = cls._xvfb_proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Feed-dead alert broadcast
    # ------------------------------------------------------------------

    @staticmethod
    async def _broadcast_feed_dead(url: str, source_name: str, reason: str) -> None:
        try:
            payload = json.dumps({
                "type": "feed_dead",
                "feed_url": url,
                "source": source_name,
                "state": source_name,
                "state_name": source_name,
                "parse_mode": "browser",
                "reason": reason,
            })
            async with aioredis.from_url(settings.redis_url) as client:
                await client.publish("govdashboard:ws", payload)
        except Exception:
            logger.warning("Failed to broadcast feed_dead for %s", url, exc_info=True)
