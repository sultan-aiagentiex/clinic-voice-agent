"""
Unit tests for app.core.security.

No real credentials or network calls: the OIDC verifier is exercised by
monkeypatching the token-decode step, and the Twilio check computes a real
signature locally with a throwaway token.
"""
import asyncio

import pytest
from fastapi import HTTPException

import app.core.security as security
from app.core.config import settings


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def restore_settings():
    """Snapshot and restore the auth-related settings around each test."""
    saved = {
        "AUTH_ENFORCE": settings.AUTH_ENFORCE,
        "DIALOGFLOW_SA_EMAIL": settings.DIALOGFLOW_SA_EMAIL,
        "OIDC_AUDIENCE": settings.OIDC_AUDIENCE,
        "TWILIO_AUTH_TOKEN": settings.TWILIO_AUTH_TOKEN,
    }
    yield
    for k, v in saved.items():
        setattr(settings, k, v)


def _raise_invalid(_token):
    raise ValueError("bad token")


class TestDialogflowOidc:
    def test_logonly_missing_token_is_allowed(self, restore_settings):
        # Phase A: no token -> logged but allowed through (returns False, no raise).
        settings.AUTH_ENFORCE = False
        assert run(security.verify_dialogflow_oidc(authorization=None)) is False

    def test_enforce_missing_token_rejected_401(self, restore_settings):
        settings.AUTH_ENFORCE = True
        with pytest.raises(HTTPException) as exc:
            run(security.verify_dialogflow_oidc(authorization=None))
        assert exc.value.status_code == 401

    def test_enforce_invalid_token_rejected_403(self, restore_settings, monkeypatch):
        settings.AUTH_ENFORCE = True
        monkeypatch.setattr(security, "_decode_and_verify", _raise_invalid)
        with pytest.raises(HTTPException) as exc:
            run(security.verify_dialogflow_oidc(authorization="Bearer xxx"))
        assert exc.value.status_code == 403

    def test_enforce_valid_token_correct_sa_passes(self, restore_settings, monkeypatch):
        settings.AUTH_ENFORCE = True
        settings.DIALOGFLOW_SA_EMAIL = "sa@example.iam.gserviceaccount.com"
        monkeypatch.setattr(
            security, "_decode_and_verify",
            lambda t: {"email": "sa@example.iam.gserviceaccount.com",
                       "email_verified": True, "aud": "https://svc"},
        )
        assert run(security.verify_dialogflow_oidc(authorization="Bearer good")) is True

    def test_enforce_valid_token_wrong_sa_rejected_403(self, restore_settings, monkeypatch):
        settings.AUTH_ENFORCE = True
        settings.DIALOGFLOW_SA_EMAIL = "sa@example.iam.gserviceaccount.com"
        monkeypatch.setattr(
            security, "_decode_and_verify",
            lambda t: {"email": "attacker@evil.com", "email_verified": True},
        )
        with pytest.raises(HTTPException) as exc:
            run(security.verify_dialogflow_oidc(authorization="Bearer good"))
        assert exc.value.status_code == 403

    def test_enforce_audience_under_base_passes(self, restore_settings, monkeypatch):
        settings.AUTH_ENFORCE = True
        settings.OIDC_AUDIENCE = "https://svc.run.app"
        settings.DIALOGFLOW_SA_EMAIL = "x@y.com"
        monkeypatch.setattr(
            security, "_decode_and_verify",
            lambda t: {"email": "x@y.com", "email_verified": True,
                       "aud": "https://svc.run.app/api/tools/book-appointment"},
        )
        assert run(security.verify_dialogflow_oidc(authorization="Bearer good")) is True

    def test_enforce_without_expected_sa_rejected_403(self, restore_settings, monkeypatch):
        # Any Google account can get a valid token, so an unset email must not pass.
        settings.AUTH_ENFORCE = True
        settings.OIDC_AUDIENCE = ""
        settings.DIALOGFLOW_SA_EMAIL = ""
        monkeypatch.setattr(
            security, "_decode_and_verify",
            lambda t: {"email": "x@y.com", "email_verified": True},
        )
        with pytest.raises(HTTPException) as exc:
            run(security.verify_dialogflow_oidc(authorization="Bearer good"))
        assert exc.value.status_code == 403

    def test_enforce_audience_outside_base_rejected_403(self, restore_settings, monkeypatch):
        settings.AUTH_ENFORCE = True
        settings.OIDC_AUDIENCE = "https://svc.run.app"
        monkeypatch.setattr(
            security, "_decode_and_verify",
            lambda t: {"email": "x@y.com", "email_verified": True,
                       "aud": "https://attacker.run.app/api/tools/book-appointment"},
        )
        with pytest.raises(HTTPException) as exc:
            run(security.verify_dialogflow_oidc(authorization="Bearer good"))
        assert exc.value.status_code == 403

    def test_logonly_invalid_token_is_allowed(self, restore_settings, monkeypatch):
        # Even an invalid token is allowed through in log-only mode.
        settings.AUTH_ENFORCE = False
        monkeypatch.setattr(security, "_decode_and_verify", _raise_invalid)
        assert run(security.verify_dialogflow_oidc(authorization="Bearer xxx")) is False


class TestTwilioSignature:
    def test_no_token_configured_returns_false(self, restore_settings):
        settings.TWILIO_AUTH_TOKEN = ""
        assert security.verify_twilio_signature(
            "https://YOUR-SERVICE.run.app/api/twilio/voice", {}, "sig"
        ) is False

    def test_valid_signature_passes(self, restore_settings):
        from twilio.request_validator import RequestValidator

        token = "test_token_123"
        settings.TWILIO_AUTH_TOKEN = token
        url = "https://YOUR-SERVICE.run.app/api/twilio/voice"
        params = {"From": "+15145550199", "CallSid": "CA123"}
        valid_sig = RequestValidator(token).compute_signature(url, params)
        assert security.verify_twilio_signature(url, params, valid_sig) is True

    def test_bad_signature_fails(self, restore_settings):
        settings.TWILIO_AUTH_TOKEN = "test_token_123"
        assert security.verify_twilio_signature(
            "https://YOUR-SERVICE.run.app/api/twilio/voice",
            {"From": "+15145550199"},
            "obviously-wrong-signature",
        ) is False
