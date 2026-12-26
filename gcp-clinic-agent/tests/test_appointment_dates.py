"""
Unit tests for appointment time normalization.

Pure-function tests — no Supabase/Dialogflow/network. They cover the formats the
LLM realistically passes for appointment_time, which previously crashed booking
(e.g. "09:00 AM" -> "Invalid isoformat string").
"""
from datetime import datetime

import pytest

from app.services.appointment_service import normalize_appointment_time


FALLBACK = "2026-06-12"  # the slot date the caller already chose


class TestHumanTimesWithFallbackDate:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("09:00 AM", datetime(2026, 6, 12, 9, 0)),
            ("9am", datetime(2026, 6, 12, 9, 0)),
            ("9 AM", datetime(2026, 6, 12, 9, 0)),
            ("2pm", datetime(2026, 6, 12, 14, 0)),
            ("2:30 PM", datetime(2026, 6, 12, 14, 30)),
            ("14:00", datetime(2026, 6, 12, 14, 0)),
            ("9:30", datetime(2026, 6, 12, 9, 30)),
            ("11h00", datetime(2026, 6, 12, 11, 0)),
        ],
    )
    def test_bare_time_uses_fallback_date(self, raw, expected):
        assert normalize_appointment_time(raw, FALLBACK) == expected


class TestIsoStrings:
    def test_full_iso(self):
        assert normalize_appointment_time("2026-06-12T09:00:00") == datetime(2026, 6, 12, 9, 0)

    def test_iso_with_space(self):
        assert normalize_appointment_time("2026-06-12 14:30") == datetime(2026, 6, 12, 14, 30)

    def test_iso_with_offset_strips_tz(self):
        # Force-clinic-timezone strategy: the offset is dropped, wall-clock kept.
        assert normalize_appointment_time("2026-06-12T09:00:00-04:00") == datetime(2026, 6, 12, 9, 0)

    def test_iso_ignores_fallback(self):
        # A full datetime carries its own date; fallback is irrelevant.
        assert normalize_appointment_time("2026-07-01T08:00:00", FALLBACK) == datetime(2026, 7, 1, 8, 0)


class TestDialogflowDict:
    def test_date_time_dict(self):
        d = {"year": 2026, "month": 6, "day": 12, "hours": 9, "minutes": 0}
        assert normalize_appointment_time(d) == datetime(2026, 6, 12, 9, 0)


class TestInvalid:
    @pytest.mark.parametrize("bad", ["", "   ", "not a time", "banana"])
    def test_unparseable_raises_value_error(self, bad):
        with pytest.raises(ValueError):
            normalize_appointment_time(bad, FALLBACK)
