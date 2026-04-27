"""Unit tests for app.dateutils — the shared event-date parsing module."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.dateutils import (
    from_date_only,
    parse_event_date,
    parse_html_event_date,
    parse_iso_event_date,
    parse_rss_event_date,
    parse_us_human_date,
    to_naive_utc,
)


class TestToNaiveUtc:
    def test_naive_passthrough(self) -> None:
        dt = datetime(2026, 1, 5, 12, 0)
        assert to_naive_utc(dt) == dt
        assert to_naive_utc(dt).tzinfo is None

    def test_negative_offset_converts(self) -> None:
        eastern = timezone(timedelta(hours=-5))
        dt = datetime(2026, 1, 5, 9, 0, tzinfo=eastern)
        assert to_naive_utc(dt) == datetime(2026, 1, 5, 14, 0)

    def test_positive_offset_converts(self) -> None:
        plus_two = timezone(timedelta(hours=2))
        dt = datetime(2026, 1, 5, 14, 0, tzinfo=plus_two)
        assert to_naive_utc(dt) == datetime(2026, 1, 5, 12, 0)

    def test_utc_aware_strips_tz(self) -> None:
        dt = datetime(2026, 1, 5, 14, 0, tzinfo=timezone.utc)
        result = to_naive_utc(dt)
        assert result == datetime(2026, 1, 5, 14, 0)
        assert result.tzinfo is None


class TestFromDateOnly:
    def test_returns_noon_utc(self) -> None:
        assert from_date_only(date(2026, 1, 5)) == datetime(2026, 1, 5, 12, 0, 0)


class TestParseIsoEventDate:
    def test_none_input(self) -> None:
        assert parse_iso_event_date(None) is None

    def test_empty_string(self) -> None:
        assert parse_iso_event_date("") is None
        assert parse_iso_event_date("   ") is None

    def test_date_only_yields_noon(self) -> None:
        assert parse_iso_event_date("2026-01-05") == datetime(2026, 1, 5, 12, 0, 0)

    def test_zulu_suffix(self) -> None:
        assert parse_iso_event_date("2026-01-05T14:30:00Z") == datetime(2026, 1, 5, 14, 30, 0)

    def test_negative_offset(self) -> None:
        assert parse_iso_event_date("2026-01-05T09:30:00-05:00") == datetime(2026, 1, 5, 14, 30, 0)

    def test_positive_offset(self) -> None:
        assert parse_iso_event_date("2026-01-05T16:30:00+02:00") == datetime(2026, 1, 5, 14, 30, 0)

    def test_naive_iso(self) -> None:
        assert parse_iso_event_date("2026-01-05T14:30:00") == datetime(2026, 1, 5, 14, 30, 0)

    def test_garbage_returns_none(self) -> None:
        assert parse_iso_event_date("not a date") is None

    def test_non_string_returns_none(self) -> None:
        assert parse_iso_event_date(12345) is None  # type: ignore[arg-type]

    def test_microseconds_preserved(self) -> None:
        result = parse_iso_event_date("2026-01-05T14:30:00.123456Z")
        assert result == datetime(2026, 1, 5, 14, 30, 0, 123456)


class TestParseRssEventDate:
    def test_published_parsed_struct_time(self) -> None:
        entry = {"published_parsed": (2026, 1, 5, 14, 30, 0, 0, 5, 0)}
        assert parse_rss_event_date(entry) == datetime(2026, 1, 5, 14, 30, 0)

    def test_falls_back_to_updated_parsed(self) -> None:
        entry = {
            "published_parsed": None,
            "updated_parsed": (2026, 1, 5, 14, 30, 0, 0, 5, 0),
        }
        assert parse_rss_event_date(entry) == datetime(2026, 1, 5, 14, 30, 0)

    def test_rfc822_with_negative_offset(self) -> None:
        entry = {"published": "Tue, 14 Jan 2026 09:00:00 -0500"}
        assert parse_rss_event_date(entry) == datetime(2026, 1, 14, 14, 0, 0)

    def test_rfc822_with_zulu_offset(self) -> None:
        entry = {"published": "Tue, 14 Jan 2026 09:00:00 +0000"}
        assert parse_rss_event_date(entry) == datetime(2026, 1, 14, 9, 0, 0)

    def test_rfc822_with_named_zone_gmt(self) -> None:
        entry = {"published": "Tue, 14 Jan 2026 09:00:00 GMT"}
        assert parse_rss_event_date(entry) == datetime(2026, 1, 14, 9, 0, 0)

    def test_struct_time_takes_precedence_over_string(self) -> None:
        entry = {
            "published_parsed": (2026, 1, 5, 14, 30, 0, 0, 5, 0),
            "published": "Tue, 14 Jan 2026 09:00:00 -0500",
        }
        assert parse_rss_event_date(entry) == datetime(2026, 1, 5, 14, 30, 0)

    def test_empty_entry(self) -> None:
        assert parse_rss_event_date({}) is None

    def test_none_entry(self) -> None:
        assert parse_rss_event_date(None) is None

    def test_garbage_string_returns_none(self) -> None:
        assert parse_rss_event_date({"published": "this is not a date"}) is None


class TestParseHtmlEventDate:
    def test_match_first_format(self) -> None:
        assert parse_html_event_date("January 5, 2026", ["%B %d, %Y"]) == datetime(2026, 1, 5, 12, 0)

    def test_match_later_format(self) -> None:
        assert parse_html_event_date(
            "01/05/2026", ["%B %d, %Y", "%m/%d/%Y"]
        ) == datetime(2026, 1, 5, 12, 0)

    def test_with_time_skips_noon_normalization(self) -> None:
        assert parse_html_event_date(
            "01/05/2026 09:30", ["%m/%d/%Y %H:%M"]
        ) == datetime(2026, 1, 5, 9, 30)

    def test_no_match_returns_none(self) -> None:
        assert parse_html_event_date("nonsense", ["%Y-%m-%d"]) is None

    def test_empty_returns_none(self) -> None:
        assert parse_html_event_date("", ["%Y-%m-%d"]) is None
        assert parse_html_event_date(None, ["%Y-%m-%d"]) is None

    def test_strips_whitespace(self) -> None:
        assert parse_html_event_date("  2026-01-05  ", ["%Y-%m-%d"]) == datetime(2026, 1, 5, 12, 0)


class TestParseUsHumanDate:
    def test_basic_match(self) -> None:
        assert parse_us_human_date("Governor signed January 5, 2026") == datetime(2026, 1, 5, 12, 0)

    def test_ordinal_suffix(self) -> None:
        assert parse_us_human_date("Effective March 1st, 2026") == datetime(2026, 3, 1, 12, 0)
        assert parse_us_human_date("Filed March 22nd, 2026") == datetime(2026, 3, 22, 12, 0)
        assert parse_us_human_date("Issued March 23rd, 2026") == datetime(2026, 3, 23, 12, 0)
        assert parse_us_human_date("Issued March 24th, 2026") == datetime(2026, 3, 24, 12, 0)

    def test_lowercase(self) -> None:
        assert parse_us_human_date("decided october 12, 2025") == datetime(2025, 10, 12, 12, 0)

    def test_no_comma(self) -> None:
        assert parse_us_human_date("issued July 4 2026") == datetime(2026, 7, 4, 12, 0)

    def test_no_match(self) -> None:
        assert parse_us_human_date("no date in this text") is None

    def test_empty(self) -> None:
        assert parse_us_human_date("") is None
        assert parse_us_human_date(None) is None

    def test_first_match_wins(self) -> None:
        text = "Signed January 5, 2026 and revised March 10, 2026"
        assert parse_us_human_date(text) == datetime(2026, 1, 5, 12, 0)


class TestParseEventDate:
    def test_dispatch_iso_string(self) -> None:
        assert parse_event_date("2026-01-05") == datetime(2026, 1, 5, 12, 0)

    def test_dispatch_dict_struct_time(self) -> None:
        entry = {"published_parsed": (2026, 1, 5, 14, 0, 0, 0, 5, 0)}
        assert parse_event_date(entry) == datetime(2026, 1, 5, 14, 0)

    def test_dispatch_date(self) -> None:
        assert parse_event_date(date(2026, 1, 5)) == datetime(2026, 1, 5, 12, 0)

    def test_dispatch_naive_datetime(self) -> None:
        dt = datetime(2026, 1, 5, 14, 0)
        assert parse_event_date(dt) == dt

    def test_dispatch_aware_datetime(self) -> None:
        eastern = timezone(timedelta(hours=-5))
        dt = datetime(2026, 1, 5, 9, 0, tzinfo=eastern)
        assert parse_event_date(dt) == datetime(2026, 1, 5, 14, 0)

    def test_dispatch_struct_time_object(self) -> None:
        import time as time_mod
        st = time_mod.struct_time((2026, 1, 5, 14, 0, 0, 0, 5, 0))
        assert parse_event_date(st) == datetime(2026, 1, 5, 14, 0)

    def test_hints_force_html_format(self) -> None:
        assert parse_event_date("01/05/2026", hints={"formats": ["%m/%d/%Y"]}) == datetime(2026, 1, 5, 12, 0)

    def test_none(self) -> None:
        assert parse_event_date(None) is None


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2026-01-05T00:00:00Z", datetime(2026, 1, 5, 0, 0, 0)),
        ("2026-12-31T23:59:59-08:00", datetime(2027, 1, 1, 7, 59, 59)),
        ("2026-06-15", datetime(2026, 6, 15, 12, 0, 0)),
    ],
)
def test_parse_iso_event_date_cross_dst(raw: str, expected: datetime) -> None:
    assert parse_iso_event_date(raw) == expected
