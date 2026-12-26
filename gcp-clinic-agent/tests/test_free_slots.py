"""
Which times are offered and booked. A fake Supabase client applies the same
filters as the real one; no network is used.
"""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import appointment_service
from app.services.appointment_service import CLINIC_TIMEZONE, is_missing_date


class FakeSupabase:
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        return FakeQuery(self.tables.setdefault(name, []))


class FakeQuery:
    def __init__(self, rows):
        self.all_rows = self.rows = rows

    def select(self, *_args):
        return self

    def _keep(self, column, test):
        self.rows = [row for row in self.rows if test(row[column])]
        return self

    def eq(self, column, value):
        return self._keep(column, lambda v: v == value)

    def gte(self, column, value):
        return self._keep(column, lambda v: v >= value)

    def lte(self, column, value):
        return self._keep(column, lambda v: v <= value)

    def lt(self, column, value):
        return self._keep(column, lambda v: v < value)

    def insert(self, row):
        self.rows = [{**row, "id": "12345678-0000"}]
        self.all_rows.extend(self.rows)
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


# A Monday to Friday week far enough ahead that every slot is in the future
MONDAY = datetime.now(CLINIC_TIMEZONE).date() + timedelta(days=14)
MONDAY -= timedelta(days=MONDAY.weekday())


def shift(day_of_week, start, end, **extra):
    return {"doctor_id": "d1", "day_of_week": day_of_week, "is_active": True,
            "start_time": start, "end_time": end, "effective_from": None, "effective_until": None, **extra}


def visit(day, clock, minutes):
    start = CLINIC_TIMEZONE.localize(datetime.combine(day, datetime.strptime(clock, "%H:%M").time()))
    return {"doctor_id": "d1", "status": "scheduled", "duration_minutes": minutes,
            "appointment_datetime": start.astimezone(appointment_service.pytz.utc).isoformat()}


@pytest.fixture
def clinic(monkeypatch):
    def build(shifts, visits=(), days_off=()):
        db = FakeSupabase(
            doctors=[{"id": "d1", "last_name": "Roy", "status": "active"}],
            doctor_availability=list(shifts),
            doctor_exceptions=[{"doctor_id": "d1", "exception_date": day.isoformat()} for day in days_off],
            appointments=list(visits),
        )
        monkeypatch.setattr(appointment_service, "get_supabase", lambda: db)
        return db
    return build


def run(function, **params):
    result = asyncio.run(function({"sessionInfo": {"parameters": params}}))
    return result.get("sessionInfo", {}).get("parameters", {}), result["fulfillmentResponse"]["messages"]


def times(day):
    found, _ = run(appointment_service.get_slots_for_day, date=day.isoformat())
    return [slot["time"] for slot in found.get("daily_slots", [])]


def dates(**params):
    found, _ = run(appointment_service.find_available_dates, **params)
    return {d["date"]: d["status"] for d in found.get("available_dates", [])}


@pytest.mark.parametrize("text", ["3:00 PM", "3pm", "15:00", "at 3 PM", "Tuesday at 3 PM", "January 5 at 3 PM"])
def test_a_time_without_a_full_date_is_not_booked(clinic, text):
    db = clinic([shift(day, "00:00:00", "23:30:00") for day in range(7)])
    params, messages = run(appointment_service.book_appointment, patient_id="p1", appointment_time=text)
    assert params == {}
    assert "full date" in messages[0]["text"]["text"][0]
    assert db.tables["appointments"] == []


@pytest.mark.parametrize("text", ["2027-01-12T15:00:00", "2027-01-12 15:00", "January 12, 2027 at 3 PM"])
def test_a_full_date_is_recognised(text):
    assert not is_missing_date(text)


def test_the_confirmation_says_the_day_and_time(clinic):
    clinic([shift(1, "09:00:00", "17:00:00")])
    params, messages = run(appointment_service.book_appointment, patient_id="p1", appointment_time=f"{MONDAY}T14:00:00")
    assert params["booking_status"] == "confirmed"
    assert f"Dr. Roy on Monday, {MONDAY.strftime('%B')} {MONDAY.day} at 2:00 PM" in messages[0]["text"]["text"][0]


def test_a_fully_booked_last_day_is_not_offered(clinic):
    friday = MONDAY + timedelta(days=4)
    clinic([shift(4, "09:00:00", "17:00:00"), shift(5, "09:00:00", "17:00:00")], [visit(friday, "09:00", 480)])
    # The search starts 3 days before the requested date and ends on that Friday
    found = dates(start_date=(friday - timedelta(days=3)).isoformat(), date_range="3")
    assert (friday - timedelta(days=1)).isoformat() in found
    assert friday.isoformat() not in found


def test_an_evening_visit_blocks_its_slot(clinic):
    # 8 PM in Montreal is already the next day in UTC
    clinic([shift(1, "19:00:00", "21:00:00")], [visit(MONDAY, "20:00", 30)])
    assert times(MONDAY) == ["07:00 PM", "07:30 PM", "08:30 PM"]


def test_a_split_day_offers_both_shifts(clinic):
    clinic([shift(1, "09:00:00", "10:00:00"), shift(1, "14:00:00", "15:00:00")])
    assert times(MONDAY) == ["09:00 AM", "09:30 AM", "02:00 PM", "02:30 PM"]
    assert dates(start_date=MONDAY.isoformat(), date_range="1")[MONDAY.isoformat()] == "All Day"


def test_old_and_future_schedules_are_ignored(clinic):
    before, after = (MONDAY - timedelta(days=1)).isoformat(), (MONDAY + timedelta(days=1)).isoformat()
    clinic([
        shift(1, "07:00:00", "08:00:00", effective_until=before),
        shift(1, "09:00:00", "10:00:00", effective_from=before, effective_until=after),
        shift(1, "11:00:00", "12:00:00", effective_from=after),
    ])
    assert times(MONDAY) == ["09:00 AM", "09:30 AM"]


def test_a_day_off_has_no_slots(clinic):
    clinic([shift(1, "09:00:00", "10:00:00")], days_off=[MONDAY])
    assert times(MONDAY) == []
    assert MONDAY.isoformat() not in dates(start_date=MONDAY.isoformat(), date_range="1")


def test_the_search_looks_further_when_the_window_is_empty(clinic):
    clinic([shift(1, "09:00:00", "10:00:00")], days_off=[MONDAY])
    assert (MONDAY + timedelta(days=7)).isoformat() in dates(start_date=MONDAY.isoformat(), date_range="1")


def test_a_huge_range_is_limited(clinic):
    clinic([shift(day, "09:00:00", "10:00:00") for day in range(7)])
    assert len(dates(date_range="200000")) <= appointment_service.MAX_DAYS_TO_SCAN + 1
