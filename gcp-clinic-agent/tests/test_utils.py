"""
Unit tests for app.services.utils.

These are pure-function tests: they require NO Twilio, Dialogflow, Supabase,
or GCP credentials and run with `pytest` alone.
"""
import pytest

from app.services.utils import normalize_phone_canada, get_param


class TestNormalizePhoneCanada:
    """Phone numbers should normalize to E.164 (+1XXXXXXXXXX) or raise ValueError."""

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("5145550199", "+15145550199"),        # bare 10-digit
            ("514-555-0199", "+15145550199"),       # dashed
            ("(514) 555-0199", "+15145550199"),     # formatted with spaces/parens
            ("+15145550199", "+15145550199"),        # already E.164
            ("15145550199", "+15145550199"),         # 11-digit with leading 1
        ],
    )
    def test_valid_numbers_normalize_to_e164(self, raw, expected):
        assert normalize_phone_canada(raw) == expected

    def test_accepts_dialogflow_dict_shape(self):
        # Dialogflow may pass a structured object instead of a string.
        assert normalize_phone_canada({"formatted": "5145550199"}) == "+15145550199"

    def test_accepts_list_and_uses_first_element(self):
        assert normalize_phone_canada(["5145550199"]) == "+15145550199"

    @pytest.mark.parametrize("bad", ["123", "", "abcdef"])
    def test_invalid_input_raises_value_error(self, bad):
        with pytest.raises(ValueError):
            normalize_phone_canada(bad)

    def test_empty_list_raises_value_error(self):
        with pytest.raises(ValueError):
            normalize_phone_canada([])


class TestGetParam:
    """get_param resolves parameters with priority: Session > Page > Intent."""

    def test_reads_from_session(self):
        payload = {"sessionInfo": {"parameters": {"phone_number": "session-val"}}}
        assert get_param(payload, "phone_number") == "session-val"

    def test_reads_from_page_form(self):
        payload = {
            "pageInfo": {
                "formInfo": {
                    "parameterInfo": [
                        {"displayName": "phone_number", "value": "page-val"}
                    ]
                }
            }
        }
        assert get_param(payload, "phone_number") == "page-val"

    def test_reads_from_intent(self):
        payload = {
            "intentInfo": {"parameters": {"phone_number": {"resolvedValue": "intent-val"}}}
        }
        assert get_param(payload, "phone_number") == "intent-val"

    def test_session_takes_priority_over_page(self):
        payload = {
            "sessionInfo": {"parameters": {"phone_number": "session-val"}},
            "pageInfo": {
                "formInfo": {
                    "parameterInfo": [
                        {"displayName": "phone_number", "value": "page-val"}
                    ]
                }
            },
        }
        assert get_param(payload, "phone_number") == "session-val"

    def test_missing_parameter_returns_none(self):
        assert get_param({}, "phone_number") is None
