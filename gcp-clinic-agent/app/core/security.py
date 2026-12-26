"""
Request authentication for the backend.

Two callers reach this service, each authenticated differently:

* Dialogflow CX  -> /api/webhook, /api/tools/*  : Google-signed OIDC ID token
  (the agent's "Service agent token -> ID token" setting). Verified by
  `verify_dialogflow_oidc`, used as a FastAPI router dependency.

* Twilio         -> /api/twilio/voice           : X-Twilio-Signature HMAC,
  validated by `verify_twilio_signature` inside the voice handler.

* Twilio         -> /api/twilio/media-stream    : a short-lived token that the
  voice handler issues for one call (`create_stream_token`) and the WebSocket
  checks before it does anything else (`verify_stream_token`).

The first two honour `settings.AUTH_ENFORCE` (on by default). While it is False,
failures are logged but allowed through, so the OIDC audience and service-account
email can be confirmed from logs. The stream token is always required.
"""
import asyncio
import hashlib
import hmac
import logging
import time

from fastapi import Header, HTTPException

from app.core.config import settings

logger = logging.getLogger(__name__)


def _decode_and_verify(token: str) -> dict:
    """
    Verify a Google-signed OIDC ID token's signature, expiry, and issuer, and
    return its claims. Raises on any failure. Isolated so tests can monkeypatch it.

    Audience is intentionally NOT checked here: Dialogflow CX sets a different
    per-endpoint audience for each tool/webhook URL (e.g. .../api/tools/book-
    appointment), so a single fixed audience can't match them all. The caller
    instead checks the audience against the service's base URL prefix.
    """
    from google.oauth2 import id_token as google_id_token
    from google.auth.transport import requests as google_requests

    return google_id_token.verify_oauth2_token(
        token, google_requests.Request(), audience=None
    )


async def verify_dialogflow_oidc(authorization: str = Header(None)):
    """
    FastAPI dependency for Dialogflow CX routes (/api/webhook, /api/tools/*).

    Verifies the OIDC ID token Dialogflow sends in the Authorization header.
    In log-only mode (AUTH_ENFORCE False) returns False instead of raising, so
    the request still proceeds while we observe the token claims.
    """
    enforce = settings.AUTH_ENFORCE

    def deny(status_code: int, reason: str):
        logger.warning(f"Dialogflow OIDC denied: {reason}")
        if enforce:
            raise HTTPException(status_code=status_code, detail=reason)
        return False

    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()

    if not token:
        return deny(401, "Missing identity token")

    try:
        # In a thread: it fetches Google's keys, and waiting here would delay other calls' audio
        claims = await asyncio.to_thread(_decode_and_verify, token)
    except Exception as e:
        logger.warning(f"Identity token check failed: {type(e).__name__}")
        return deny(403, "Invalid identity token")

    email = claims.get("email")
    aud = claims.get("aud", "")
    logger.info(
        "Dialogflow OIDC token claims: "
        f"email={email} aud={aud} email_verified={claims.get('email_verified')}"
    )

    # Audience binding: Dialogflow uses a per-endpoint audience, so require the
    # token's audience to fall under our service's base URL rather than equal a
    # single fixed value.
    base = settings.OIDC_AUDIENCE
    if base and not aud.startswith(base):
        return deny(403, "Token audience is not under the expected service URL")

    expected_sa = settings.DIALOGFLOW_SA_EMAIL
    if not expected_sa:
        return deny(403, "DIALOGFLOW_SA_EMAIL is not configured")
    if email != expected_sa:
        return deny(403, f"Caller {email} is not the expected service account")
    if not claims.get("email_verified", False):
        return deny(403, "Token email not verified")

    return True


def verify_twilio_signature(url: str, params: dict, signature: str) -> bool:
    """
    Validate Twilio's X-Twilio-Signature for a request.

    `url` must be the exact public URL Twilio called (https + the run.app host).
    Returns False if no auth token is configured or the signature is invalid.
    """
    if not settings.TWILIO_AUTH_TOKEN:
        return False

    from twilio.request_validator import RequestValidator

    validator = RequestValidator(settings.TWILIO_AUTH_TOKEN)
    return validator.validate(url, params, signature)


# --- Media stream token ------------------------------------------------------
# Twilio does not sign the WebSocket upgrade in a way we can rely on, so the
# signed /voice request hands the stream a token bound to that call and number.

STREAM_TOKEN_TTL_SECONDS = 120

# Calls whose token was already used on this instance, with the expiry time.
# A replay on another instance is still limited by the short expiry.
_used_stream_calls: dict = {}


def _sign_stream(call_sid: str, caller_number: str, expires: int) -> str:
    key = hashlib.sha256(
        f"media-stream\0{settings.API_KEY}\0{settings.TWILIO_AUTH_TOKEN}".encode()
    ).digest()
    message = f"{call_sid}\0{caller_number}\0{expires}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def create_stream_token(call_sid: str, caller_number: str) -> str:
    """Create the token that lets one call open its media stream."""
    expires = int(time.time()) + STREAM_TOKEN_TTL_SECONDS
    return f"{expires}.{_sign_stream(call_sid, caller_number, expires)}"


def verify_stream_token(token: str, call_sid: str, caller_number: str) -> bool:
    """
    Check a stream token against the call and number the stream claims.
    Each token works once and only for a short time.
    """
    if not token or not call_sid:
        return False
    try:
        expires_text, signature = token.split(".", 1)
        expires = int(expires_text)
    except ValueError:
        return False

    now = time.time()
    if expires < now:
        return False
    expected = _sign_stream(call_sid, caller_number, expires)
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        return False

    for sid in [s for s, exp in _used_stream_calls.items() if exp < now]:
        del _used_stream_calls[sid]
    if call_sid in _used_stream_calls:
        return False
    _used_stream_calls[call_sid] = expires
    return True
