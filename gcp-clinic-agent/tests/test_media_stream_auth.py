"""
The call audio WebSocket must refuse anyone who did not come through a call
Twilio signed. No network is used: Dialogflow is replaced with a fake.
"""
import asyncio
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

import app.core.security as security
from app.api import twilio
from app.core.config import settings
from app.main import app

CALLER = "+15145550123"
VOICE_URL = "https://testserver/api/twilio/voice"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENFORCE", True)
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "test-twilio-token")
    security._used_stream_calls.clear()


@pytest.fixture
def dialogflow(monkeypatch):
    """Records every request that would have reached Dialogflow."""
    requests = []

    class FakeSessions:
        def __init__(self, **_kwargs):
            self.transport = self

        async def close(self):
            requests.append("closed")

        def session_path(self, **_kwargs):
            return "projects/p/locations/l/agents/a/sessions/s"

        async def detect_intent(self, request):
            requests.append(request)
            return SimpleNamespace(query_result=None, output_audio=b"\xff" * 160)

    monkeypatch.setattr(twilio, "SessionsAsyncClient", FakeSessions)
    return requests


def start_message(params, call_sid="CA1"):
    return {"event": "start", "start": {"streamSid": "MZ1", "callSid": call_sid, "customParameters": params}}


def assert_refused(messages, dialogflow):
    with TestClient(app).websocket_connect("/api/twilio/media-stream") as ws:
        for message in messages:
            ws.send_json(message)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_text()
    assert exc.value.code == 1008
    assert dialogflow == []


def test_signed_call_reaches_the_agent(dialogflow):
    form = {"CallSid": "CA1", "From": CALLER, "FromCity": "Montreal"}
    signature = RequestValidator("test-twilio-token").compute_signature(VOICE_URL, form)
    client = TestClient(app)
    reply = client.post("/api/twilio/voice", data=form,
                        headers={"X-Twilio-Signature": signature, "X-Forwarded-Proto": "https"})
    assert reply.status_code == 200
    params = dict(re.findall(r'<Parameter name="(\w+)" value="([^"]*)"', reply.text))

    with client.websocket_connect("/api/twilio/media-stream") as ws:
        ws.send_json({"event": "connected"})
        ws.send_json(start_message(params))
        assert ws.receive_json()["event"] == "media"
        assert ws.receive_json()["event"] == "mark"
        ws.send_json({"event": "stop"})
    assert dialogflow[1:] == ["closed"]
    assert dict(dialogflow[0].query_params.parameters)["user_phone"] == CALLER


@pytest.mark.parametrize("headers", [{}, {"X-Twilio-Signature": "wrong"}])
def test_unsigned_call_gets_no_token(headers):
    reply = TestClient(app).post("/api/twilio/voice", data={"CallSid": "CA1", "From": CALLER}, headers=headers)
    assert reply.status_code == 403


def test_call_is_refused_when_signatures_cannot_be_checked(monkeypatch):
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "")
    assert TestClient(app).post("/api/twilio/voice", data={"From": CALLER}).status_code == 403


def test_stream_without_token_is_refused(dialogflow):
    assert_refused([start_message({"caller_number": CALLER})], dialogflow)


def test_stream_token_is_required_even_in_log_only_mode(dialogflow, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENFORCE", False)
    assert_refused([start_message({"caller_number": CALLER})], dialogflow)


def test_audio_before_start_is_refused(dialogflow):
    assert_refused([{"event": "media", "media": {"payload": ""}}], dialogflow)


def test_token_cannot_be_used_for_another_number(dialogflow):
    token = security.create_stream_token("CA1", CALLER)
    assert_refused([start_message({"caller_number": "+15145550199", "stream_token": token})], dialogflow)


def test_token_cannot_be_used_for_another_call():
    token = security.create_stream_token("CA1", CALLER)
    assert not security.verify_stream_token(token, "CA2", CALLER)


def test_token_works_once():
    token = security.create_stream_token("CA1", CALLER)
    assert security.verify_stream_token(token, "CA1", CALLER)
    assert not security.verify_stream_token(token, "CA1", CALLER)


def test_token_expires(monkeypatch):
    token = security.create_stream_token("CA1", CALLER)
    later = security.time.time() + security.STREAM_TOKEN_TTL_SECONDS + 5
    monkeypatch.setattr(security.time, "time", lambda: later)
    assert not security.verify_stream_token(token, "CA1", CALLER)


@pytest.mark.parametrize("token", ["", "x", "abc.def", "9999999999.", "9999999999.é"])
def test_malformed_tokens_are_refused(token):
    assert not security.verify_stream_token(token, "CA1", CALLER)
