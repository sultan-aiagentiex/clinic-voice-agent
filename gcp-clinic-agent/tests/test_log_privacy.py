"""Patient data must not reach the logs."""
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from app.core.logging import PIIRedactingFormatter, configure_logging, describe_error
from app.core.security import verify_dialogflow_oidc
from app.main import app

redact = PIIRedactingFormatter().redact


@pytest.mark.parametrize("secret", [
    "+15145550123", "5145550123", "514-555-0123", "(514) 555-0123", "1 514 555 0123", "%2B15145550123",
    "marie.t@example.com", "1234-567-890-AB", "1234567890ab",
])
def test_patterns_are_masked(secret):
    out = redact(f"caller={secret} end")
    assert "REDACTED" in out and out.endswith(" end")
    assert not any(part in out for part in ("0123", "marie", "567", "example"))


@pytest.mark.parametrize("text", [
    "2026-12-26 10:15:30,123 - app - INFO - Request completed in 0.1234s with status 200",
    "Booking appointment: Local=2027-01-12 09:00:00-05:00, UTC=2027-01-12T14:00:00+00:00",
])
def test_ordinary_lines_stay_readable(text):
    assert redact(text) == text


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\x85", "\u2028"])
def test_a_caller_cannot_add_log_lines(line_break):
    text = f"3 PM{line_break}2026-12-26 - app - INFO - Fake entry"
    record = logging.LogRecord("app", logging.INFO, "", 0, "Booking: Raw=%s", (text,), None)
    out = PIIRedactingFormatter("%(levelname)s - %(message)s").format(record)
    assert len(out.splitlines()) == 1
    assert "3 PM\\" in out


def test_tracebacks_keep_their_lines():
    try:
        raise ValueError("bad")
    except ValueError:
        record = logging.LogRecord("app", logging.ERROR, "", 0, "Failed", None, sys.exc_info())
    assert len(PIIRedactingFormatter("%(message)s").format(record).splitlines()) > 2


def test_database_errors_do_not_include_the_row():
    class APIError(Exception):
        code = "23514"
        message = "violates check constraint"
        details = "Failing row contains (Marie, Tremblay)"

    text = describe_error(APIError("everything, Marie Tremblay included"))
    assert "23514" in text and "Marie" not in text


def test_request_urls_are_not_logged():
    saved = logging.getLogger().handlers[:]
    try:
        configure_logging()
        assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    finally:
        logging.getLogger().handlers = saved


def test_rejected_input_is_not_logged_or_returned(caplog):
    app.dependency_overrides[verify_dialogflow_oidc] = lambda: True
    try:
        with caplog.at_level(logging.DEBUG):
            reply = TestClient(app).post("/api/tools/create-patient", json={"first_name": "Marie", "phone_number": "5145550123"})
    finally:
        app.dependency_overrides.clear()
    assert reply.status_code == 422
    assert "last_name" in reply.text and "last_name" in caplog.text
    for text in (reply.text, caplog.text):
        assert "Marie" not in text and "5145550123" not in text
