"""Unit tests for BaseGuidanceWorker framework primitives."""

from __future__ import annotations

import time

import pytest

from app.workers import guidance_base
from app.workers.guidance_base import (
    BaseGuidanceWorker,
    _TokenBucket,
    _get_bucket,
    _host_of,
)


# ---------------------------------------------------------------------------
# _TokenBucket
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_token_bucket_enforces_min_interval():
    bucket = _TokenBucket(0.2)
    await bucket.acquire()
    t0 = time.monotonic()
    await bucket.acquire()
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.18, f"second acquire returned too early: {elapsed:.3f}s"


@pytest.mark.asyncio
async def test_token_bucket_zero_interval_no_block():
    bucket = _TokenBucket(0.0)
    t0 = time.monotonic()
    await bucket.acquire()
    await bucket.acquire()
    assert time.monotonic() - t0 < 0.05


@pytest.mark.asyncio
async def test_get_bucket_is_singleton_per_host(monkeypatch):
    # Use a unique host so we don't collide with other tests in the registry.
    a = await _get_bucket("singleton-test.invalid", 5.0)
    b = await _get_bucket("singleton-test.invalid", 999.0)
    assert a is b
    assert a.min_interval_s == 5.0


def test_host_of_extracts_hostname():
    assert _host_of("https://www.justice.gov/news/rss") == "www.justice.gov"
    assert _host_of("http://example.test:8080/x") == "example.test"


# ---------------------------------------------------------------------------
# fetch() backoff behavior — uses pytest-httpx (httpx_mock fixture)
# ---------------------------------------------------------------------------


class _DummyWorker(BaseGuidanceWorker):
    source_name = "dummy"
    organization_name = "Dummy Agency"
    crawl_delay_s = 0.0
    max_attempts = 3
    initial_backoff_s = 0.01
    max_backoff_s = 0.02

    async def _collect_records(self):
        return []


@pytest.mark.asyncio
async def test_fetch_returns_response_on_first_success(httpx_mock):
    worker = _DummyWorker()
    try:
        httpx_mock.add_response(
            url="https://example.test/ok", method="GET", status_code=200, text="hi",
        )
        resp = await worker.fetch("https://example.test/ok")
        assert resp is not None
        assert resp.status_code == 200
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_fetch_retries_on_5xx_then_succeeds(httpx_mock):
    worker = _DummyWorker()
    try:
        httpx_mock.add_response(
            url="https://example.test/flaky", method="GET", status_code=503,
        )
        httpx_mock.add_response(
            url="https://example.test/flaky", method="GET", status_code=200, text="ok",
        )
        resp = await worker.fetch("https://example.test/flaky")
        assert resp is not None and resp.status_code == 200
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_fetch_terminal_4xx_no_retry(httpx_mock):
    worker = _DummyWorker()
    try:
        httpx_mock.add_response(
            url="https://example.test/forbid", method="GET", status_code=403,
        )
        resp = await worker.fetch("https://example.test/forbid")
        assert resp is None
        # Ensure we did not retry: only one request was registered.
        assert len(httpx_mock.get_requests()) == 1
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_fetch_429_is_retried(httpx_mock):
    worker = _DummyWorker()
    try:
        httpx_mock.add_response(
            url="https://example.test/throttled", method="GET", status_code=429,
        )
        httpx_mock.add_response(
            url="https://example.test/throttled", method="GET", status_code=429,
        )
        httpx_mock.add_response(
            url="https://example.test/throttled", method="GET", status_code=200,
            text="finally",
        )
        resp = await worker.fetch("https://example.test/throttled")
        assert resp is not None
        assert len(httpx_mock.get_requests()) == 3
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_fetch_gives_up_after_max_attempts(httpx_mock):
    worker = _DummyWorker()
    try:
        for _ in range(3):
            httpx_mock.add_response(
                url="https://example.test/dead", method="GET", status_code=500,
            )
        resp = await worker.fetch("https://example.test/dead")
        assert resp is None
        assert len(httpx_mock.get_requests()) == 3
    finally:
        await worker.aclose()


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def test_extract_external_id_with_capture_group():
    out = BaseGuidanceWorker._extract_external_id(
        "/cybersecurity-advisories/aa26-104a/", r"/(aa\d{2}-\d{3}[a-z])/?$",
    )
    assert out == "aa26-104a"


def test_extract_external_id_no_match_returns_none():
    out = BaseGuidanceWorker._extract_external_id(
        "/none/", r"/(aa\d{2}-\d{3}[a-z])/?$",
    )
    assert out is None


def test_extract_external_id_no_groups_returns_full_match():
    out = BaseGuidanceWorker._extract_external_id(
        "QSO-26-08-NH posted today", r"QSO-\d{2}-\d{2}",
    )
    assert out == "QSO-26-08"


def test_bootstrap_cutoff_is_in_past():
    from datetime import datetime, timedelta
    cutoff = BaseGuidanceWorker._bootstrap_cutoff()
    now = datetime.utcnow()
    delta = now - cutoff
    assert timedelta(days=364) < delta < timedelta(days=366)


# ---------------------------------------------------------------------------
# poll() dispatch routing — guidance vs press
# ---------------------------------------------------------------------------


class _NullSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def commit(self):
        pass


# ---------------------------------------------------------------------------
# fetch_rendered (Playwright path) — uses real headless chromium against a
# tiny local HTTP server that serves a JS-injected page.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetch_rendered_executes_javascript():
    """Smoke test that verifies the Playwright path runs JS before snapshotting.

    Spins up a stdlib HTTP server in a thread, serves an HTML page whose body
    is populated by an inline ``<script>`` tag. ``fetch_rendered`` must return
    the post-JS DOM, while ``fetch`` would return the pre-JS source.
    """
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    js_html = (
        "<!doctype html><html><body>"
        "<div id='target'>PRE_JS</div>"
        "<script>document.getElementById('target').textContent='POST_JS';</script>"
        "</body></html>"
    )

    class _H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(js_html.encode("utf-8"))

        def log_message(self, *_args, **_kwargs):
            pass  # silence noisy default stderr logging

    server = HTTPServer(("127.0.0.1", 0), _H)
    port = server.server_address[1]
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()

    worker = _DummyWorker()
    try:
        url = f"http://127.0.0.1:{port}/"
        rendered = await worker.fetch_rendered(
            url, wait_for_selector="#target", wait_until="domcontentloaded",
        )
        assert rendered is not None
        # Post-JS state must be visible.
        assert "POST_JS" in rendered
        # Bonus: the same URL via plain fetch should still show PRE_JS.
        plain = await worker.fetch(url)
        assert plain is not None and "PRE_JS" in plain.text
    finally:
        await worker.aclose()
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_fetch_rendered_returns_none_on_navigation_failure():
    """A bad URL returns None (no exception bubbles up)."""
    worker = _DummyWorker()
    worker.render_timeout_ms = 2000
    try:
        out = await worker.fetch_rendered(
            "http://127.0.0.1:1/never",  # nothing listens here
            wait_until="domcontentloaded",
        )
        assert out is None
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_poll_dispatches_to_correct_table(monkeypatch):
    seen_guidance: list[list[dict]] = []
    seen_press: list[list[dict]] = []

    class _Capturing(_DummyWorker):
        async def _collect_records(self):
            return [
                {"source_id": "g1", "record_type": "guidance",
                 "org_name": "X", "title": "G", "url": "u", "published_at": None},
                {"source_id": "p1", "record_type": "press",
                 "org_name": "X", "title": "P", "url": "u", "published_at": None},
                {"source_id": "g2", "record_type": "guidance",
                 "org_name": "X", "title": "G2", "url": "u", "published_at": None},
            ]

    monkeypatch.setattr(guidance_base, "async_session", lambda: _NullSession())

    async def _fake_org_map(self, db, records):
        return {}

    async def _fake_g(self, db, records, org_map):
        seen_guidance.append(list(records))
        return len(records)

    async def _fake_p(self, db, records, org_map):
        seen_press.append(list(records))
        return len(records)

    monkeypatch.setattr(_Capturing, "_build_org_map", _fake_org_map, raising=False)
    monkeypatch.setattr(_Capturing, "_persist_guidance", _fake_g, raising=False)
    monkeypatch.setattr(_Capturing, "_persist_press", _fake_p, raising=False)

    w = _Capturing()
    out = await w.poll()
    await w.aclose()

    assert len(out) == 3
    assert len(seen_guidance) == 1 and len(seen_guidance[0]) == 2
    assert len(seen_press) == 1 and len(seen_press[0]) == 1
