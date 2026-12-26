"""
A caller only reaches a patient's data with that patient's phone AND full name.
These go through the real tool endpoints; the database is a small in-memory fake.
"""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.security import verify_dialogflow_oidc
from app.main import app
from app.services import appointment_service, patient_service

PHONE = "+15145550123"
MARIE = {"phone_number": PHONE, "first_name": "Marie-Ève", "last_name": "Tremblay"}
LUC = {"phone_number": PHONE, "first_name": "Luc", "last_name": "Tremblay"}


class Query:
    def __init__(self, rows):
        self.rows, self.filters, self.change, self.new = rows, [], None, None

    def select(self, *_a): return self
    def order(self, *_a, **_k): return self
    def limit(self, *_a): return self
    def eq(self, col, val): self.filters.append(lambda r: r.get(col) == val); return self
    def in_(self, col, vals): self.filters.append(lambda r: r.get(col) in vals); return self
    def lt(self, col, val): self.filters.append(lambda r: r.get(col) < val); return self
    def lte(self, col, val): self.filters.append(lambda r: r.get(col) <= val); return self
    def gte(self, col, val): self.filters.append(lambda r: r.get(col) >= val); return self
    def update(self, change): self.change = change; return self
    def insert(self, row): self.new = row; return self

    def execute(self):
        if self.new is not None:
            row = {"id": f"new-{len(self.rows)}", **self.new}
            self.rows.append(row)
            return SimpleNamespace(data=[row])
        found = [r for r in self.rows if all(f(r) for f in self.filters)]
        for r in found:
            r.update(self.change or {})
        return SimpleNamespace(data=found)


@pytest.fixture
def db(monkeypatch):
    tables = {
        # One family on one phone, the second row in the older 10-digit format
        "patients": [
            {"id": "marie", "phone": PHONE, "first_name": "Marie-Ève", "last_name": "Tremblay"},
            {"id": "luc", "phone": PHONE[2:], "first_name": "Luc", "last_name": "Tremblay"},
        ],
        "appointments": [
            {"id": "a-marie", "patient_id": "marie", "doctor_id": "d1", "status": "scheduled",
             "appointment_datetime": "2999-01-12T15:00:00+00:00"},
            {"id": "a-luc", "patient_id": "luc", "doctor_id": "d1", "status": "scheduled",
             "appointment_datetime": "2999-01-13T15:00:00+00:00"},
        ],
        "doctors": [
            {"id": "d1", "last_name": "Roy", "status": "active"},
            {"id": "d2", "last_name": "Chen", "status": "active"},
            {"id": "d3", "last_name": "Gone", "status": "inactive"},
        ],
        "doctor_availability": [
            {"doctor_id": d, "day_of_week": day, "start_time": "09:00:00", "end_time": "17:00:00", "is_active": True}
            for d in ("d1", "d2", "d3") for day in range(7)
        ],
        "doctor_exceptions": [{"doctor_id": "d2", "exception_date": "2999-02-02"}],
    }
    fake = SimpleNamespace(table=lambda name: Query(tables[name]))
    monkeypatch.setattr(patient_service, "get_supabase", lambda: fake)
    monkeypatch.setattr(appointment_service, "get_supabase", lambda: fake)
    return tables


@pytest.fixture
def call(db):
    app.dependency_overrides[verify_dialogflow_oidc] = lambda: True
    client = TestClient(app)
    yield lambda tool, body: client.post(f"/api/tools/{tool}", json=body)
    app.dependency_overrides.clear()


def found_appointment(reply):
    return reply.json().get("sessionInfo", {}).get("parameters", {}).get("appointment_id")


@pytest.mark.parametrize("first,last", [("Marie-Ève", "Tremblay"), ("marie eve", "TREMBLAY")])
def test_right_phone_and_name_finds_the_patient(call, first, last):
    body = call("search-patient", {"phone_number": "514-555-0123", "first_name": first, "last_name": last}).json()
    assert body["patient_id"] == "marie"
    assert body["last_doctor_name"] == "Dr. Roy"


@pytest.mark.parametrize("phone", [{"$number": "15145550123"}, {"original": "514 555 0123"}])
def test_phone_formats_the_agent_sends_are_understood(call, phone):
    assert call("search-patient", {**MARIE, "phone_number": phone}).json()["patient_id"] == "marie"
    assert found_appointment(call("search-appointment", {**MARIE, "phone_number": phone})) == "a-marie"


@pytest.mark.parametrize("names", [{}, {"first_name": "Marie-Ève"}, {"first_name": "", "last_name": ""}])
def test_phone_alone_reveals_nothing(call, names):
    body = call("search-patient", {"phone_number": PHONE, **names}).json()
    assert body["patient_id"] is None and body["last_doctor_name"] is None
    assert "Tremblay" not in str(body)
    assert found_appointment(call("search-appointment", {"phone_number": PHONE, **names})) is None


def test_wrong_name_and_unknown_phone_get_the_same_answer(call):
    wrong_name = call("search-patient", {**MARIE, "first_name": "Paul"}).json()
    unknown = call("search-patient", {**MARIE, "phone_number": "+15145550188"}).json()
    assert wrong_name == {**unknown, "first_name": wrong_name["first_name"]}
    assert wrong_name["patient_id"] is None


def test_people_sharing_a_phone_get_their_own_appointment(call):
    assert found_appointment(call("search-appointment", MARIE)) == "a-marie"
    assert found_appointment(call("search-appointment", LUC)) == "a-luc"


@pytest.mark.parametrize("who", [
    {}, {"phone_number": PHONE}, LUC, {**MARIE, "first_name": "Paul"}, {**MARIE, "phone_number": "12"},
])
def test_cannot_cancel_someone_elses_appointment(call, db, who):
    call("cancel-appointment", {"appointment_id": "a-marie", **who})
    assert [a["status"] for a in db["appointments"]] == ["scheduled", "scheduled"]


def test_patient_can_cancel_their_own_appointment(call, db):
    reply = call("cancel-appointment", {"appointment_id": "a-marie", **MARIE})
    assert "cancelled" in str(reply.json())
    assert [a["status"] for a in db["appointments"]] == ["cancelled", "scheduled"]


def test_registering_does_not_open_another_persons_profile(call, db):
    body = call("create-patient", {**MARIE, "first_name": "Paul"}).json()
    assert body["patient_id"] not in ("marie", "luc", None)
    assert call("create-patient", MARIE).json()["patient_id"] == "marie"
    assert len(db["patients"]) == 3


@pytest.mark.parametrize("sent,saved", [(True, "emergency"), ("yes", "emergency"), (False, "regular"), (None, "regular")])
def test_emergency_and_reason_are_saved(call, db, sent, saved):
    reply = call("book-appointment", {
        "patient_id": "marie", "doctor_id": "d1", "appointment_time": "2999-02-01T10:00:00",
        "visit_reason": "Broken tooth", "is_emergency": sent,
    })
    assert reply.json()["status"] == "confirmed"
    assert db["appointments"][-1]["appointment_type"] == saved
    assert db["appointments"][-1]["notes"] == "Broken tooth"


def test_booking_without_a_reason_still_works(call, db):
    reply = call("book-appointment", {"patient_id": "marie", "appointment_time": "2999-02-01T10:00:00", "visit_reason": None})
    assert reply.json()["status"] == "confirmed"
    assert db["appointments"][-1]["notes"] == "No reason provided"


# --- The right doctor, at a time they are free ---

TEN = "2999-02-01T10:00:00"


def book(call, time=TEN, doctor="d2"):
    return call("book-appointment", {"patient_id": "marie", "doctor_id": doctor, "appointment_time": time})


def test_every_slot_names_its_doctor_id(call):
    slots = call("get-slots-for-day", {"date": "2999-02-01"}).json()["daily_slots"]
    assert {(s["doctor_name"], s["doctor_id"]) for s in slots} == {("Dr. Roy", "d1"), ("Dr. Chen", "d2")}


def test_booking_keeps_the_chosen_doctor(call, db):
    body = book(call).json()
    assert (body["status"], body["doctor_name"]) == ("confirmed", "Dr. Chen")
    assert db["appointments"][-1]["doctor_id"] == "d2"


@pytest.mark.parametrize("doctor", ["made-up-id", "d3"])
def test_unknown_or_inactive_doctor_is_refused(call, db, doctor):
    reply = book(call, doctor=doctor)
    assert reply.status_code == 422 and reply.json()["status"] == "failed"
    assert len(db["appointments"]) == 2


def test_same_doctor_cannot_be_booked_twice(call, db):
    assert book(call).status_code == 200
    assert book(call).status_code == 422
    assert len(db["appointments"]) == 3
    slots = call("get-slots-for-day", {"date": "2999-02-01", "doctor_id": "d2"}).json()["daily_slots"]
    assert "10:00 AM" not in [s["time"] for s in slots]


def test_no_preference_gets_a_doctor_who_is_free(call):
    names = [book(call, doctor=None).json()["doctor_name"] for _ in range(3)]
    assert set(names) == {"Dr. Chen", "Dr. Roy", None}  # The third finds nobody free


@pytest.mark.parametrize("time", [
    "2999-02-01T08:30:00",  # before opening
    "2999-02-01T17:00:00",  # after closing
    "2999-02-02T10:00:00",  # Dr. Chen's day off
    "2020-02-03T10:00:00",  # in the past
])
def test_times_the_doctor_does_not_work_are_refused(call, db, time):
    assert book(call, time=time).status_code == 422
    assert len(db["appointments"]) == 2


@pytest.mark.parametrize("pref,hours", [("morning", {"AM"}), ("afternoon", {"PM"}), ("any", {"AM", "PM"})])
def test_time_preference_is_respected(call, pref, hours):
    slots = call("get-slots-for-day", {"date": "2999-02-01", "time_preference": pref}).json()["daily_slots"]
    assert {s["time"][-2:] for s in slots} == hours


def test_utc_times_are_refused_instead_of_booked_hours_late(call, db):
    # 14:00Z is 9 AM in Montreal, but would be read as 2 PM
    reply = book(call, time="2999-02-01T14:00:00Z")
    assert reply.status_code == 422 and "local time" in reply.json()["message"]
    assert len(db["appointments"]) == 2


def test_found_appointment_is_given_in_clinic_time(call):
    params = call("search-appointment", MARIE).json()["sessionInfo"]["parameters"]
    assert params["appointment_time"] == "2999-01-12T10:00:00"  # Stored as 15:00 UTC


@pytest.mark.parametrize("asked", ["15:00", "15:00:00", "3 PM", "3:00 p.m.", "15h00", "15h"])
def test_asking_for_a_free_time_returns_only_that_time(call, asked):
    body = call("get-slots-for-day", {"date": "2999-02-01", "time_preference": asked}).json()
    assert {s["time"] for s in body["daily_slots"]} == {"03:00 PM"}
    assert body["message"] == "03:00 PM is available with the doctors listed."


def test_asking_for_a_taken_time_returns_the_closest(call):
    book(call)
    body = call("get-slots-for-day", {"date": "2999-02-01", "time_preference": "10:00", "doctor_id": "d2"}).json()
    assert [s["time"] for s in body["daily_slots"]] == ["09:30 AM", "10:30 AM"]
    assert "NOT available" in body["message"]


@pytest.mark.parametrize("asked", [None, "evening", "25:00", "3"])
def test_unclear_time_preference_returns_the_whole_day(call, asked):
    body = call("get-slots-for-day", {"date": "2999-02-01", "time_preference": asked}).json()
    assert body["message"] == "32 slots found."


def test_found_dates_are_not_reported_as_missing(call):
    body = call("find-available-dates", {"date_range": "7"}).json()
    assert body["available_dates"] and body["message"] != "No dates found."


@pytest.mark.parametrize("wrap", [lambda key, value: {"$string": value}, lambda key, value: {key: value}])
def test_wrapped_values_are_understood(call, wrap):
    wrapped = {key: wrap(key, value) for key, value in MARIE.items()}
    assert call("search-patient", wrapped).json() == call("search-patient", MARIE).json()
    assert call("search-patient", wrapped).json()["patient_id"] == "marie"


def test_wrapped_booking_keeps_the_doctor(call, db):
    body = {"patient_id": "marie", "doctor_id": "d2", "appointment_time": TEN, "visit_reason": "checkup"}
    reply = call("book-appointment", {key: {"$string": value} for key, value in body.items()})
    assert reply.json()["doctor_name"] == "Dr. Chen"
    assert db["appointments"][-1]["doctor_id"] == "d2"


def test_search_lists_every_visit_with_its_doctor(call):
    book(call)
    found = call("search-appointment", MARIE).json()["sessionInfo"]["parameters"]["appointments"]
    assert [(a["appointment_time"], a["doctor_id"]) for a in found][-1] == (TEN, "d2")
    assert len(found) == 2 and found[-1]["doctor_name"] == "Dr. Chen"


def test_losing_a_race_for_the_same_time_offers_another(call, monkeypatch):
    class Overlap(Exception):
        code = "23P01"  # What the database raises when someone booked it first

    def refuse(self, _row):
        raise Overlap()

    monkeypatch.setattr(Query, "insert", refuse)
    reply = book(call)
    assert reply.status_code == 422 and "not available" in reply.json()["message"]
