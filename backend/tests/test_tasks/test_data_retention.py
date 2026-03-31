"""Tests for data retention task."""

from __future__ import annotations

import pytest
from app.tasks.data_retention import ARCHIVE_DAYS


class TestDataRetentionConfig:
    def test_archive_days_is_three_years(self):
        assert ARCHIVE_DAYS == 365 * 3

    def test_archive_days_positive(self):
        assert ARCHIVE_DAYS > 0
