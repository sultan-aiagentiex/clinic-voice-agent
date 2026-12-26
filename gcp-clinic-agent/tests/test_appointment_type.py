"""
The database only accepts these appointment types, so booking must never send
another one. A fake Supabase client applies the same rule; no network is used.
"""
import asyncio
from types import SimpleNamespace

import pytest

from app.services import appointment_service

ALLOWED_TYPES = {"regular", "emergency", "follow_up"}


class FakeSupabase:
    def __init__(self):
        self.inserted = None
        self._result = []

    def table(self, name):
        self._result = [{"id": "doctor-1"}] if name == "doctors" else []
        return self

    def select(self, *_args):
        return self

    def eq(self, *_args):
        return self

    def limit(self, *_args):
        return self

    def insert(self, row):
        if row["appointment_type"] not in ALLOWED_TYPES:
            raise Exception("violates check constraint appointments_appointment_type_check")
        self.inserted = row
        self._result = [{"id": "12345678-0000"}]
        return self

    def execute(self):
        return SimpleNamespace(data=self._result)


@pytest.mark.parametrize(
    "extra,expected",
    [
        ({}, "regular"),
        ({"status": "new_patient"}, "regular"),
        ({"status": "new_patient", "is_emergency": "true"}, "emergency"),
        ({"status": "existing_patient", "visit_reason": "Follow up"}, "follow_up"),
    ],
)
def test_booking_uses_a_type_the_database_accepts(monkeypatch, extra, expected):
    db = FakeSupabase()
    monkeypatch.setattr(appointment_service, "get_supabase", lambda: db)
    monkeypatch.setattr(appointment_service, "find_free_slots", lambda _db, day, _doctors: [
        {"datetime": day, "doctor_id": "doctor-1", "doctor_name": "Dr. Roy"}])
    params = {"patient_id": "patient-1", "appointment_time": "2027-01-12T09:00:00", **extra}

    result = asyncio.run(appointment_service.book_appointment({"sessionInfo": {"parameters": params}}))

    assert result.get("sessionInfo", {}).get("parameters", {}).get("booking_status") == "confirmed"
    assert db.inserted["appointment_type"] == expected
