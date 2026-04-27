"""Per-worker date-extraction fixture tests.

Locks in the date-parsing behavior introduced in Phase A.3 so the timeline
keeps showing the *real* government-action date (signing, decision,
introduction, posting, hearing) instead of falling back to ``created_at``.
"""

from __future__ import annotations

from datetime import datetime, timezone


def _is_naive_utc_noon(dt: datetime, year: int, month: int, day: int) -> bool:
    """Date-only inputs must land on noon UTC (naive) per ``app.dateutils``."""
    return (
        dt.tzinfo is None
        and dt.year == year
        and dt.month == month
        and dt.day == day
        and dt.hour == 12
        and dt.minute == 0
    )


# ---------------------------------------------------------------------------
# state_gov_worker._extract_action_date
# ---------------------------------------------------------------------------


def test_state_gov_extracts_eo_signing_date_from_title() -> None:
    from app.workers.state_gov_worker import _EO_ACTION_RE, _extract_action_date

    title = "Governor signs Executive Order 24-12 on March 5, 2026"
    result = _extract_action_date(title, None, _EO_ACTION_RE)

    assert result is not None
    assert _is_naive_utc_noon(result, 2026, 3, 5)


def test_state_gov_extracts_eo_signing_date_from_summary_when_title_missing() -> None:
    from app.workers.state_gov_worker import _EO_ACTION_RE, _extract_action_date

    summary = "The proclamation, issued on April 17, 2026, takes effect immediately."
    result = _extract_action_date("Daily briefing", summary, _EO_ACTION_RE)

    assert result is not None
    assert _is_naive_utc_noon(result, 2026, 4, 17)


def test_state_gov_judicial_decision_date() -> None:
    from app.workers.state_gov_worker import _JUDICIAL_ACTION_RE, _extract_action_date

    title = "Court ruled in favor of petitioner on January 15, 2026"
    result = _extract_action_date(title, None, _JUDICIAL_ACTION_RE)

    assert result is not None
    assert _is_naive_utc_noon(result, 2026, 1, 15)


def test_state_gov_guidance_effective_date() -> None:
    from app.workers.state_gov_worker import _GUIDANCE_ACTION_RE, _extract_action_date

    summary = "New advisory becomes effective on July 1, 2026 statewide."
    result = _extract_action_date("Advisory issued", summary, _GUIDANCE_ACTION_RE)

    assert result is not None
    assert _is_naive_utc_noon(result, 2026, 7, 1)


def test_state_gov_returns_none_when_no_verb_anchored_date() -> None:
    from app.workers.state_gov_worker import _EO_ACTION_RE, _extract_action_date

    assert _extract_action_date("Random press release", None, _EO_ACTION_RE) is None
    assert (
        _extract_action_date("Press release dated March 5, 2026", None, _EO_ACTION_RE)
        is None
    ), "Bare date without an action verb must not be treated as a signing date."


# ---------------------------------------------------------------------------
# openstates._extract_action_dates
# ---------------------------------------------------------------------------


def test_openstates_extracts_introduced_and_last_action_dates() -> None:
    from app.workers.openstates import _extract_action_dates

    actions = [
        {
            "date": "2026-01-10",
            "classification": ["introduction", "reading-1"],
            "order": 1,
        },
        {"date": "2026-02-03", "classification": ["referral-committee"], "order": 2},
        {"date": "2026-03-15", "classification": ["passage"], "order": 3},
    ]

    introduced, last_action = _extract_action_dates(actions)

    assert introduced is not None and _is_naive_utc_noon(introduced, 2026, 1, 10)
    assert last_action is not None and _is_naive_utc_noon(last_action, 2026, 3, 15)


def test_openstates_uses_array_position_when_order_missing() -> None:
    from app.workers.openstates import _extract_action_dates

    actions = [
        {"date": "2026-01-10", "classification": ["introduction"]},
        {"date": "2026-04-01", "classification": ["amendment"]},
    ]

    introduced, last_action = _extract_action_dates(actions)

    assert introduced is not None and _is_naive_utc_noon(introduced, 2026, 1, 10)
    assert last_action is not None and _is_naive_utc_noon(last_action, 2026, 4, 1)


def test_openstates_handles_empty_or_invalid_input() -> None:
    from app.workers.openstates import _extract_action_dates

    assert _extract_action_dates([]) == (None, None)
    assert _extract_action_dates(None) == (None, None)
    assert _extract_action_dates("not a list") == (None, None)


# ---------------------------------------------------------------------------
# courtlistener: prefer date_decided over date_filed in cluster payloads
# ---------------------------------------------------------------------------


def test_courtlistener_prefers_date_decided() -> None:
    from app.workers.courtlistener import _parse_naive_dt

    cluster = {"date_decided": "2026-04-10", "date_filed": "2026-01-02"}
    chosen = _parse_naive_dt(cluster.get("date_decided")) or _parse_naive_dt(
        cluster.get("date_filed"),
    )

    assert chosen is not None and _is_naive_utc_noon(chosen, 2026, 4, 10)


def test_courtlistener_falls_back_to_date_filed_when_decided_missing() -> None:
    from app.workers.courtlistener import _parse_naive_dt

    cluster = {"date_decided": None, "date_filed": "2026-01-02"}
    chosen = _parse_naive_dt(cluster.get("date_decided")) or _parse_naive_dt(
        cluster.get("date_filed"),
    )

    assert chosen is not None and _is_naive_utc_noon(chosen, 2026, 1, 2)


def test_courtlistener_returns_none_for_blank_inputs() -> None:
    from app.workers.courtlistener import _parse_naive_dt

    assert _parse_naive_dt(None) is None
    assert _parse_naive_dt("") is None


# ---------------------------------------------------------------------------
# sam_contracts_worker._parse_date — handles MM/DD/YYYY and ISO variants
# ---------------------------------------------------------------------------


def test_sam_parses_mm_dd_yyyy_posted_date() -> None:
    from app.workers.sam_contracts_worker import _parse_date

    parsed = _parse_date("04/17/2026")
    assert parsed is not None and _is_naive_utc_noon(parsed, 2026, 4, 17)


def test_sam_parses_iso_date() -> None:
    from app.workers.sam_contracts_worker import _parse_date

    parsed = _parse_date("2026-04-17")
    assert parsed is not None and _is_naive_utc_noon(parsed, 2026, 4, 17)


def test_sam_parses_iso_datetime() -> None:
    from app.workers.sam_contracts_worker import _parse_date

    parsed = _parse_date("2026-04-17T15:30:00")
    assert parsed is not None
    assert parsed.tzinfo is None
    assert (parsed.year, parsed.month, parsed.day) == (2026, 4, 17)
    assert (parsed.hour, parsed.minute) == (15, 30)


def test_sam_returns_none_for_blank() -> None:
    from app.workers.sam_contracts_worker import _parse_date

    assert _parse_date(None) is None
    assert _parse_date("") is None


# ---------------------------------------------------------------------------
# Federal Register: parse_iso_event_date pipeline used by the worker
# ---------------------------------------------------------------------------


def test_federal_register_signing_date_prefers_signing_over_publication() -> None:
    from app.dateutils import parse_iso_event_date

    doc = {"signing_date": "2026-03-05", "publication_date": "2026-03-08"}
    signing_dt = parse_iso_event_date(doc.get("signing_date")) or parse_iso_event_date(
        doc.get("publication_date"),
    )
    assert signing_dt is not None and _is_naive_utc_noon(signing_dt, 2026, 3, 5)


def test_federal_register_signing_date_falls_back_to_publication() -> None:
    from app.dateutils import parse_iso_event_date

    doc = {"signing_date": None, "publication_date": "2026-03-08"}
    signing_dt = parse_iso_event_date(doc.get("signing_date")) or parse_iso_event_date(
        doc.get("publication_date"),
    )
    assert signing_dt is not None and _is_naive_utc_noon(signing_dt, 2026, 3, 8)


def test_federal_register_iso_with_timezone_normalizes_to_naive_utc() -> None:
    from app.dateutils import parse_iso_event_date

    parsed = parse_iso_event_date("2026-03-05T10:00:00-05:00")
    assert parsed is not None
    assert parsed.tzinfo is None
    expected = datetime(2026, 3, 5, 15, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)
    assert parsed == expected
