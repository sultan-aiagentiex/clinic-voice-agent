---
file: gcp-clinic-agent/app/api/twilio.py
endpoints:
  - POST /api/twilio/voice
  - WS /api/twilio/media-stream
related_docs:
  - ../architecture/DATA_FLOW.md
  - WEBHOOK_API.md
---

# Twilio Voice API

Voice integration endpoints for handling phone calls via Twilio.

## Architecture

```
Twilio → /api/twilio/voice (HTTP) → TwiML Response
                                          ↓
                               WebSocket upgrade
                                          ↓
        /api/twilio/media-stream (WS) ← Real-time audio
                                          ↓
                               Dialogflow CX processing
```

## Endpoints

### POST /api/twilio/voice

Handles incoming Twilio voice calls. Returns TwiML to upgrade to WebSocket.

**Request** (from Twilio):
```
POST /api/twilio/voice
Content-Type: application/x-www-form-urlencoded

AccountSid=AC123...
ApiVersion=2010-04-01
CallSid=CA123...
CallStatus=ringing
Called=+18005551234
Caller=+14165550123
CallerCity=Toronto
CallerState=ON
CallerCountry=CA
Direction=inbound
From=+14165550123
To=+18005551234
```

**Response** (TwiML):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="wss://clinic-agent-...run.app/api/twilio/media-stream">
            <Parameter name="caller_number" value="+14165550123"/>
            <Parameter name="caller_city" value="Toronto"/>
            <Parameter name="caller_state" value="ON"/>
            <Parameter name="caller_country" value="CA"/>
            <Parameter name="stream_token" value="1767225600.9f2c..."/>
        </Stream>
    </Connect>
</Response>
```

**Security**: Validates Twilio request signature using `RequestValidator`:
```python
validator = RequestValidator(TWILIO_AUTH_TOKEN)
is_valid = validator.validate(url, params, signature)
if not is_valid:
    raise HTTPException(status_code=403)
```
The request is also refused if `TWILIO_AUTH_TOKEN` is not set.

---

### WS /api/twilio/media-stream

WebSocket endpoint for real-time bidirectional audio streaming.

**Connection URL**:
```
wss://clinic-agent-...run.app/api/twilio/media-stream
```

**Security**: Twilio's signature covers `/voice` only, so `/voice` adds a
`stream_token` to the TwiML. It is an HMAC over the call SID, the caller's number
and an expiry time 2 minutes ahead. The first message after `connected` must be a
`start` that carries a valid token for the same call and number. Otherwise the
socket is closed with code 1008 before Dialogflow or the database is used. A token
works once.

**Twilio Message Types**:

| Event | Direction | Description |
|-------|-----------|-------------|
| `connected` | Twilio → Server | WebSocket connected |
| `start` | Twilio → Server | Media stream starting |
| `media` | Twilio → Server | Audio chunk (mulaw) |
| `stop` | Twilio → Server | Call ended |
| `mark` | Server → Twilio | Audio playback marker |
| `media` | Server → Twilio | Audio response chunk |
| `clear` | Server → Twilio | Clear audio buffer |

## Audio Processing

### Input Audio (User Speech)

- **Encoding**: mulaw (μ-law)
- **Sample Rate**: 8000 Hz
- **Chunk Size**: ~20ms of audio per message
- **Base64 Encoded**: Yes

```python
# Decode incoming audio
audio_chunk = base64.b64decode(message['media']['payload'])
```

### Silence Detection

The system uses silence detection for turn-taking:

```python
SILENCE_THRESHOLD = 500   # RMS energy threshold
SILENCE_DURATION = 1.2    # Seconds of silence to trigger
MAX_TURN_SECONDS = 10.0   # Maximum turn length

def calculate_rms(audio_chunk):
    """Calculate RMS energy of audio."""
    # Convert mulaw to linear PCM for RMS calculation
    linear_audio = audioop.ulaw2lin(audio_chunk, 2)
    return audioop.rms(linear_audio, 2)

# In message handler:
rms = calculate_rms(audio_chunk)
if rms > SILENCE_THRESHOLD:
    # User is speaking
    is_speaking = True
    silence_start = None
else:
    # Silence detected
    if is_speaking and silence_start is None:
        silence_start = time.time()
    elif silence_start and (time.time() - silence_start) > SILENCE_DURATION:
        # End of turn - process audio
        await process_turn(audio_buffer)
```

### Output Audio (Agent Speech)

- **Encoding**: mulaw (μ-law)
- **Sample Rate**: 8000 Hz
- **Frame Size**: 20ms (160 bytes)
- **Pacing**: 0.02 seconds per frame

```python
async def stream_audio_response(websocket, audio_bytes):
    """Stream TTS audio back to Twilio."""
    FRAME_SIZE = 160  # 20ms at 8kHz mulaw

    for i in range(0, len(audio_bytes), FRAME_SIZE):
        chunk = audio_bytes[i:i + FRAME_SIZE]
        payload = base64.b64encode(chunk).decode('utf-8')

        await websocket.send_json({
            "event": "media",
            "streamSid": stream_sid,
            "media": {
                "payload": payload
            }
        })

        await asyncio.sleep(0.02)  # Pace at 20ms per frame

    # Mark end of audio
    await websocket.send_json({
        "event": "mark",
        "streamSid": stream_sid,
        "mark": {"name": "end_of_response"}
    })
```

## Dialogflow CX Integration

### Session Configuration

```python
PROJECT_ID = settings.GCP_PROJECT_ID
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = settings.DIALOGFLOW_AGENT_ID
LANGUAGE_CODE = "en-US"
DIALOGFLOW_ENDPOINT = "northamerica-northeast1-dialogflow.googleapis.com"
```

### Audio Input Configuration

```python
from google.cloud.dialogflowcx_v3 import (
    SessionsAsyncClient,
    DetectIntentRequest,
    QueryInput,
    AudioInput,
    InputAudioConfig,
    AudioEncoding
)

input_audio_config = InputAudioConfig(
    audio_encoding=AudioEncoding.AUDIO_ENCODING_MULAW,
    sample_rate_hertz=8000,
    single_utterance=False
)
```

### Sending Audio to Dialogflow

```python
async def detect_intent_audio(session_client, session_path, audio_bytes, session_params):
    """Send audio to Dialogflow CX and get response."""

    query_input = QueryInput(
        audio=AudioInput(
            config=input_audio_config,
            audio=audio_bytes
        ),
        language_code=LANGUAGE_CODE
    )

    request = DetectIntentRequest(
        session=session_path,
        query_input=query_input,
        query_params={
            "parameters": session_params
        },
        output_audio_config={
            "audio_encoding": AudioEncoding.AUDIO_ENCODING_MULAW,
            "sample_rate_hertz": 8000
        }
    )

    response = await session_client.detect_intent(request=request)
    return response
```

### Session Parameters Passed

```python
session_params = {
    "phone_number": caller_number,
    "caller_id": caller_number,
    "user_phone": caller_number,
    "caller_city": caller_city,
    "caller_state": caller_state,
    "caller_country": caller_country,
    "current_time": datetime.now(CLINIC_TIMEZONE).isoformat(),
    "human_date": datetime.now(CLINIC_TIMEZONE).strftime("%A, %B %d, %Y"),
    "clinic_time_zone": "America/Toronto"
}
```

## Call Session Management

### Session State

```python
class CallSession:
    session_id: str           # UUID for this call
    stream_sid: str           # Twilio stream ID
    caller_number: str        # Caller phone number
    audio_buffer: bytearray   # Accumulated audio
    is_speaking: bool         # User currently speaking
    agent_speaking: bool      # Agent playing audio
    silence_start: float      # When silence began
    turn_start: float         # When turn began
    transcript_lines: list    # Conversation transcript
    call_start: datetime      # Call start time
```

### Half-Duplex Model

The system uses half-duplex (one speaker at a time):

```python
# When agent is speaking, ignore user audio
if session.agent_speaking:
    return  # Don't process user input

# When user starts speaking during agent speech
if session.agent_speaking and user_is_speaking:
    # Optionally: barge-in handling
    await websocket.send_json({"event": "clear", "streamSid": stream_sid})
    session.agent_speaking = False
```

## Call Logging

Calls are logged to Supabase at the end:

```python
async def save_call_transcript(session):
    """Save call transcript to database."""
    duration = datetime.now() - session.call_start
    duration_str = f"{int(duration.total_seconds() // 60)}:{int(duration.total_seconds() % 60):02d}"

    data = {
        "caller_name": session.caller_number,  # Updated to patient name if identified
        "call_type": "inbound",
        "outcome": "completed",
        "duration": duration_str,
        "date_time": session.call_start.isoformat(),
        "transcript": "\n".join(session.transcript_lines)
    }

    supabase.table("calls").insert(data).execute()
```

## Configuration Constants

```python
# Dialogflow
PROJECT_ID = settings.GCP_PROJECT_ID
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = settings.DIALOGFLOW_AGENT_ID
LANGUAGE_CODE = "en-US"

# Audio processing
SILENCE_THRESHOLD = 500      # RMS energy
SILENCE_DURATION = 1.2       # Seconds
MAX_TURN_SECONDS = 10.0      # Maximum turn length
FRAME_SIZE = 160             # 20ms at 8kHz
FRAME_DURATION = 0.02        # Seconds

# Timezone
CLINIC_TIMEZONE = pytz.timezone('America/Toronto')
```

## Error Handling

### WebSocket Disconnection
```python
@websocket.on_disconnect
async def on_disconnect():
    await save_call_transcript(session)
    logger.info(f"Call ended: {session.session_id}")
```

### Dialogflow Errors
```python
try:
    response = await detect_intent_audio(...)
except Exception as e:
    logger.error(f"Dialogflow error: {e}")
    # Play error audio to user
    await play_error_message(websocket)
```

## Testing

### Local Testing with ngrok

1. Start local server: `uvicorn app.main:app --port 8000`
2. Expose with ngrok: `ngrok http 8000`
3. Update Twilio webhook URL
4. Call your Twilio number

### Simulating Audio

```python
# Generate test audio (silence)
test_audio = b'\xff' * 160  # 20ms of mulaw silence

# Send to WebSocket
await ws.send_json({
    "event": "media",
    "streamSid": "test-stream",
    "media": {
        "payload": base64.b64encode(test_audio).decode()
    }
})
```
