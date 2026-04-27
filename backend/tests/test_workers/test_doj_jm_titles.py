"""Tests for DojJmTitlesWorker (B.8)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.workers.doj_jm_titles import (
    DOJ_BASE,
    DOJ_ORG_NAME,
    JM_TITLE_PATHS,
    DojJmTitlesWorker,
    _content_hash,
    _extract_main_text,
)


FIX_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "doj"
JM_V1 = FIX_DIR / "jm_title_7_v1.html"
JM_V2 = FIX_DIR / "jm_title_7_v2.html"


def test_extract_main_text_strips_chrome():
    text = _extract_main_text(JM_V1.read_text(encoding="utf-8"))
    assert "JM Title 7" in text
    assert "Criminal Enforcement" in text
    assert "nav stuff" not in text
    assert "footer" not in text


def test_content_hash_stable_for_same_input():
    txt = "hello world"
    assert _content_hash(txt) == _content_hash(txt)
    assert _content_hash(txt) != _content_hash(txt + " ")


def test_content_hash_changes_when_body_changes():
    h1 = _content_hash(_extract_main_text(JM_V1.read_text(encoding="utf-8")))
    h2 = _content_hash(_extract_main_text(JM_V2.read_text(encoding="utf-8")))
    assert h1 != h2


@pytest.mark.asyncio
async def test_collect_records_emits_one_per_title(httpx_mock):
    """When all 10 titles return the same body, we get 10 candidate records."""
    body = JM_V1.read_text(encoding="utf-8")
    for slug, _label in JM_TITLE_PATHS:
        httpx_mock.add_response(
            url=f"{DOJ_BASE}/jm/{slug}", method="GET", text=body,
        )
    w = DojJmTitlesWorker()
    w.crawl_delay_s = 0.0
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    assert len(records) == len(JM_TITLE_PATHS) == 10
    for r in records:
        assert r["record_type"] == "guidance"
        assert r["org_name"] == DOJ_ORG_NAME
        assert r["category"] == "justice_manual"
        assert r["document_type"] == "manual_revision"
        assert r["source_id"].startswith("doj_jm::")
        assert r["external_id"] in {p[0] for p in JM_TITLE_PATHS}


@pytest.mark.asyncio
async def test_source_id_changes_when_body_revised(httpx_mock):
    """v1 and v2 of the same title produce DIFFERENT source_ids (the dedup key).

    This is the property that makes the persistence layer write a new row for a
    revision while skipping unchanged polls.
    """
    body_v1 = JM_V1.read_text(encoding="utf-8")
    body_v2 = JM_V2.read_text(encoding="utf-8")

    # Single-title test: only stub the one slug we care about, but stub
    # ALL slugs so the worker doesn't try to make unmocked requests.
    target_slug = "title-7-antitrust"
    other_body = "<html><body><main><article>placeholder</article></main></body></html>"
    for slug, _ in JM_TITLE_PATHS:
        body = body_v1 if slug == target_slug else other_body
        httpx_mock.add_response(url=f"{DOJ_BASE}/jm/{slug}", method="GET", text=body)

    w = DojJmTitlesWorker()
    w.crawl_delay_s = 0.0
    try:
        first = await w._collect_records()
    finally:
        await w.aclose()
    sid1 = next(r["source_id"] for r in first if r["external_id"] == target_slug)

    # Second poll: same title, revised body
    for slug, _ in JM_TITLE_PATHS:
        body = body_v2 if slug == target_slug else other_body
        httpx_mock.add_response(url=f"{DOJ_BASE}/jm/{slug}", method="GET", text=body)

    w2 = DojJmTitlesWorker()
    w2.crawl_delay_s = 0.0
    try:
        second = await w2._collect_records()
    finally:
        await w2.aclose()
    sid2 = next(r["source_id"] for r in second if r["external_id"] == target_slug)

    assert sid1 != sid2, "source_id must change when body content changes"


@pytest.mark.asyncio
async def test_individual_title_failure_doesnt_block_others(httpx_mock):
    """If a single JM title 500s, the other 9 still produce records."""
    body = JM_V1.read_text(encoding="utf-8")
    fail_slug = "title-7-antitrust"
    for slug, _ in JM_TITLE_PATHS:
        if slug == fail_slug:
            for _ in range(5):  # exhaust max_attempts
                httpx_mock.add_response(
                    url=f"{DOJ_BASE}/jm/{slug}", method="GET", status_code=500,
                )
        else:
            httpx_mock.add_response(
                url=f"{DOJ_BASE}/jm/{slug}", method="GET", text=body,
            )

    w = DojJmTitlesWorker()
    w.crawl_delay_s = 0.0
    w.initial_backoff_s = 0.001
    w.max_backoff_s = 0.002
    try:
        records = await w._collect_records()
    finally:
        await w.aclose()

    slugs = {r["external_id"] for r in records}
    assert fail_slug not in slugs
    assert len(slugs) == len(JM_TITLE_PATHS) - 1
