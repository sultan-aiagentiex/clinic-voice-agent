"""The LLM describes a search window in several ways. All of them must be accepted."""
import pytest

from app.api.tools import FindAvailableDatesRequest


@pytest.mark.parametrize("sent,start_date,date_range", [
    ({}, None, "7"),
    ({"date_range": "14"}, None, "14"),
    ({"date_range": 14}, None, "14"),
    ({"date_range": {"start_date": "2027-01-08", "end_date": "2027-01-14"}}, "2027-01-08", "6"),
    ({"start_date": "2027-01-08", "date_range": {"end_date": "2027-01-14"}}, "2027-01-08", "6"),
    ({"date_range": {"start_date": {"year": 2027, "month": 1, "day": 8},
                     "end_date": {"year": 2027, "month": 1, "day": 14}}}, "2027-01-08", "6"),
    ({"date_range": {"start_date": "2027-01-08"}}, "2027-01-08", "7"),
    ({"date_range": {"start_date": "next week", "end_date": "later"}}, "next week", "7"),
    ({"date_range": {}}, None, "7"),
])
def test_search_window(sent, start_date, date_range):
    request = FindAvailableDatesRequest(**sent)
    assert (request.start_date, request.date_range) == (start_date, date_range)
