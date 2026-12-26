from fastapi import APIRouter, Request, Response, HTTPException, WebSocket, WebSocketDisconnect
from twilio.twiml.voice_response import VoiceResponse, Connect, Stream
from google.cloud.dialogflowcx_v3.services.sessions.async_client import SessionsAsyncClient
from google.cloud.dialogflowcx_v3.types import session, audio_config
from app.core.config import settings
from app.core.logging import describe_error
from app.core.security import create_stream_token, verify_stream_token, verify_twilio_signature
from app.db.supabase_client import get_supabase
import logging
import json
import base64
import asyncio
import uuid
import audioop
import time
from datetime import datetime
import pytz
import urllib.parse

router = APIRouter()
logger = logging.getLogger(__name__)

# Configuration
PROJECT_ID = settings.GCP_PROJECT_ID
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = settings.DIALOGFLOW_AGENT_ID
LANGUAGE_CODE = "en-US"
DIALOGFLOW_ENDPOINT = f"{LOCATION_ID}-dialogflow.googleapis.com"

# Silence Detection Settings
SILENCE_THRESHOLD = 500  # RMS energy threshold (adjust based on mic levels)
SILENCE_DURATION = 0.8   # Seconds of silence to trigger end-of-turn

# How long a new stream may take to identify itself
START_TIMEOUT_SECONDS = 10

@router.post("/voice")
async def handle_voice(request: Request):
    """
    Handle incoming voice calls from Twilio.
    Upgrades the call to a WebSocket Media Stream for real-time AI.
    """
    # --- Security: validate Twilio signature BEFORE the broad error handler ---
    # (raising inside the try/except below would be swallowed and returned as a
    # friendly 200, so the check must happen here to actually reject.)
    form_data = await request.form()
    params = dict(form_data)

    # Reconstruct the exact public URL Twilio signed. Cloud Run terminates TLS,
    # so use the forwarded proto + the public Host header.
    proto = request.headers.get("x-forwarded-proto", "https")
    host = request.headers.get("host", "")
    public_url = f"{proto}://{host}{request.url.path}"
    signature = request.headers.get("X-Twilio-Signature", "")

    if settings.TWILIO_AUTH_TOKEN:
        if not verify_twilio_signature(public_url, params, signature):
            logger.warning(
                f"Invalid Twilio signature (enforce={settings.AUTH_ENFORCE}) url={public_url}"
            )
            if settings.AUTH_ENFORCE:
                raise HTTPException(status_code=403, detail="Invalid Twilio signature")
    else:
        logger.warning(f"TWILIO_AUTH_TOKEN not set (enforce={settings.AUTH_ENFORCE})")
        if settings.AUTH_ENFORCE:
            raise HTTPException(status_code=403, detail="Twilio signature cannot be verified")
    # --------------------------------------------------------------------------

    try:
        # Construct the WebSocket URL
        host = request.headers.get("host")
        # Cloud Run terminates SSL, so we use wss://
        
        # Extract Caller Info
        # Twilio sends 'From' as the standard caller ID. 'Caller' is an alias.
        caller_number = params.get("From") or params.get("Caller", "")
        
        caller_city = params.get("FromCity", "Unknown")
        caller_state = params.get("FromState", "Unknown")
        caller_country = params.get("FromCountry", "Unknown")
        
        # Use <Parameter> tags instead of URL query params for reliability
        ws_url = f"wss://{host}/api/twilio/media-stream"

        resp = VoiceResponse()
        resp.say("Connecting to the clinic assistant.")
        connect = Connect()
        stream = connect.stream(url=ws_url)
        
        # Pass metadata as custom parameters
        stream.parameter(name="caller_number", value=caller_number)
        stream.parameter(name="caller_city", value=caller_city)
        stream.parameter(name="caller_state", value=caller_state)
        stream.parameter(name="caller_country", value=caller_country)
        # Proves to the WebSocket that this call and number came from Twilio
        stream.parameter(
            name="stream_token",
            value=create_stream_token(params.get("CallSid", ""), caller_number),
        )
        
        resp.append(connect)
        
        return Response(content=str(resp), media_type="application/xml")

    except Exception as e:
        logger.error(f"Error in Twilio Voice Handler: {describe_error(e)}")
        resp = VoiceResponse()
        resp.say("I'm sorry, an error occurred. Please try again later.")
        return Response(content=str(resp), media_type="application/xml")


async def receive_verified_start(websocket: WebSocket):
    """
    Wait for Twilio's `start` message and check its token.
    Returns the start data, or None if the stream must be refused.
    """
    # Twilio sends "connected" first, then "start"; nothing else may come before.
    for _ in range(2):
        data = json.loads(await websocket.receive_text())
        if data.get("event") == "connected":
            continue
        if data.get("event") != "start":
            return None
        start = data["start"]
        custom = start.get("customParameters") or {}
        if verify_stream_token(
            custom.get("stream_token", ""),
            start.get("callSid", ""),
            custom.get("caller_number", ""),
        ):
            return start
        return None
    return None


@router.websocket("/media-stream")
async def media_stream(websocket: WebSocket):
    """
    WebSocket endpoint for Twilio Media Streams.
    Implements "Silence Detection + Non-Streaming DetectIntent" for reliable turn-taking.
    """
    await websocket.accept()
    logger.info("WebSocket connection accepted")

    # --- Security: nothing below runs until the stream proves which call it is ---
    try:
        start = await asyncio.wait_for(receive_verified_start(websocket), START_TIMEOUT_SECONDS)
    except WebSocketDisconnect:
        return
    except Exception:
        start = None  # Too slow, or not a valid Twilio message
    if start is None:
        logger.warning("Media stream refused: missing or invalid stream token")
        await websocket.close(code=1008)
        return

    stream_sid = start["streamSid"]
    custom_params = start.get("customParameters") or {}
    caller_number = custom_params.get("caller_number") or "Unknown"  # Withheld numbers are empty
    caller_city = custom_params.get("caller_city", "Unknown")
    caller_state = custom_params.get("caller_state", "Unknown")
    caller_country = custom_params.get("caller_country", "Unknown")

    client_options = {"api_endpoint": DIALOGFLOW_ENDPOINT}
    session_client = SessionsAsyncClient(client_options=client_options)
    session_id = str(uuid.uuid4())
    session_path = session_client.session_path(
        project=PROJECT_ID, 
        location=LOCATION_ID, 
        agent=AGENT_ID, 
        session=session_id
    )

    # Audio State
    audio_buffer = bytearray()
    silence_start_time = None
    is_speaking = False # Track if user is currently speaking (energy > threshold)
    agent_speaking = True # Start True (assuming agent speaks first)
    turn_start_time = None
    MAX_TURN_SECONDS = 10.0 # Increased from 8.0
    SILENCE_DURATION = 1.2 # Increased from 0.8 to prevent chopping
    
    # Conversation State
    transcript_lines = []
    call_start_time = datetime.utcnow()
    
    async def save_call_log():
        """Saves the call transcript to Supabase."""
        if not transcript_lines:
            return
            
        try:
            full_transcript = "\n".join(transcript_lines)
            duration_seconds = (datetime.utcnow() - call_start_time).total_seconds()
            duration_str = f"{int(duration_seconds // 60)}:{int(duration_seconds % 60):02d}"
            
            data = {
                "caller_name": caller_number, # Placeholder until we identify patient
                "call_type": "inbound",
                "outcome": "completed",
                "duration": duration_str,
                "date_time": call_start_time.isoformat(),
                "transcript": full_transcript
            }
            
            # Run in a separate thread to not block
            await asyncio.to_thread(
                lambda: get_supabase().table("calls").insert(data).execute()
            )
            logger.info("Call log saved to Supabase.")
        except Exception as e:
            logger.error(f"Failed to save call log: {describe_error(e)}")

    async def process_dialogflow_request(audio_data=None, event_name=None, text_input=None):
        """
        Sends a request to Dialogflow CX (Non-Streaming) and plays back the response.
        """
        nonlocal agent_speaking
        try:
            logger.info(f"Processing Dialogflow Request. Audio: {len(audio_data) if audio_data else 0} bytes, Event: {event_name}")
            
            # Build Query Input
            if event_name:
                query_input = session.QueryInput(
                    event=session.EventInput(event=event_name),
                    language_code=LANGUAGE_CODE
                )
            elif text_input:
                query_input = session.QueryInput(
                    text=session.TextInput(text=text_input),
                    language_code=LANGUAGE_CODE
                )
            elif audio_data:
                input_audio_config = audio_config.InputAudioConfig(
                    audio_encoding=audio_config.AudioEncoding.AUDIO_ENCODING_MULAW,
                    sample_rate_hertz=8000,
                    single_utterance=False # Not needed for non-streaming
                )
                query_input = session.QueryInput(
                    audio=session.AudioInput(config=input_audio_config, audio=audio_data),
                    language_code=LANGUAGE_CODE
                )
            else:
                return

            # Output Audio Config
            output_audio_config = audio_config.OutputAudioConfig(
                audio_encoding=audio_config.OutputAudioEncoding.OUTPUT_AUDIO_ENCODING_MULAW,
                sample_rate_hertz=8000,
            )

            # Inject Session Parameters (Context)
            # This allows the Agent to know the phone number and time without asking
            clinic_tz = pytz.timezone('America/Toronto')
            now = datetime.now(clinic_tz)
            current_time_str = now.isoformat()
            human_date = now.strftime("%A, %B %d, %Y") # e.g., "Saturday, January 03, 2026"
            
            params_to_send = {
                "phone_number": caller_number,
                "caller_id": caller_number, # Alias to avoid confusion with tool params
                "user_phone": caller_number, # Unique alias to avoid system conflicts
                "caller_city": caller_city,
                "caller_state": caller_state,
                "caller_country": caller_country,
                "current_time": current_time_str,
                "human_date": human_date,
                "clinic_time_zone": "America/Toronto"
            }

            query_params = session.QueryParameters(
                parameters=params_to_send
            )

            # Call Dialogflow (Async)
            request = session.DetectIntentRequest(
                session=session_path,
                query_input=query_input,
                query_params=query_params,
                output_audio_config=output_audio_config
            )

            response = await session_client.detect_intent(request=request)
            
            # Process Response
            if response.query_result:
                # Log User Transcript
                if response.query_result.transcript:
                    user_text = response.query_result.transcript
                    transcript_lines.append(f"User: {user_text}")
                
                if response.query_result.match and response.query_result.match.intent:
                    logger.info(f"Matched Intent: {response.query_result.match.intent.display_name}")
                else:
                    logger.info("Matched Intent: None (no-match)")
                    
                for msg in response.query_result.response_messages:
                    if msg.text:
                        agent_text = msg.text.text[0] if msg.text.text else ""
                        transcript_lines.append(f"Agent: {agent_text}")

            # Handle Audio Output
            output_audio = response.output_audio
            if output_audio:
                logger.info(f"Received {len(output_audio)} bytes of audio from Dialogflow")
                
                # Set agent_speaking to True before sending audio
                agent_speaking = True
                
                # Chunk audio into 20ms frames (160 bytes for 8kHz mulaw)
                FRAME_SIZE = 160
                for i in range(0, len(output_audio), FRAME_SIZE):
                    chunk = output_audio[i:i+FRAME_SIZE]
                    media_message = {
                        "event": "media",
                        "streamSid": stream_sid,
                        "media": {
                            "payload": base64.b64encode(chunk).decode("utf-8")
                        }
                    }
                    await websocket.send_text(json.dumps(media_message))
                    await asyncio.sleep(0.02) # Pace the audio sending
                
                # Send Mark
                mark_message = {
                    "event": "mark",
                    "streamSid": stream_sid,
                    "mark": {"name": "agent_response"}
                }
                await websocket.send_text(json.dumps(mark_message))
                logger.info("Sent audio chunks + mark to Twilio")
            else:
                logger.warning("No audio received from Dialogflow")
                # If no audio, we should probably allow user to speak again immediately
                agent_speaking = False

        except Exception as e:
            logger.error(f"Error in Dialogflow Request: {describe_error(e)}")
            agent_speaking = False # Ensure we don't get stuck

    try:
        logger.info(f"Stream started: {stream_sid}")

        # Trigger Welcome Intent via Text (More reliable than event)
        await process_dialogflow_request(text_input="Hello")

        while True:
            message = await websocket.receive_text()
            data = json.loads(message)
            
            if data["event"] == "media":
                # If agent is speaking, ignore incoming audio (Half-Duplex)
                if agent_speaking:
                    continue

                chunk = base64.b64decode(data["media"]["payload"])
                audio_buffer.extend(chunk)
                
                # --- Silence Detection Logic ---
                # Convert mulaw to linear for RMS calculation
                try:
                    linear_chunk = audioop.ulaw2lin(chunk, 2)
                    rms = audioop.rms(linear_chunk, 2)
                except Exception as e:
                    rms = 0 # Fallback
                
                if rms > SILENCE_THRESHOLD:
                    # User is speaking
                    if not is_speaking:
                        logger.info("Speech detected started")
                        is_speaking = True
                        turn_start_time = time.time()
                        audio_buffer = bytearray() # Optional: Clear buffer at start of speech to remove noise
                        audio_buffer.extend(chunk) # Add current chunk back
                    silence_start_time = None # Reset silence timer
                else:
                    # Silence
                    if is_speaking:
                        if silence_start_time is None:
                            silence_start_time = time.time()
                        
                        # Check duration
                        if time.time() - silence_start_time > SILENCE_DURATION:
                            logger.info(f"Silence detected ({SILENCE_DURATION}s). Processing turn.")
                            is_speaking = False
                            silence_start_time = None
                            turn_start_time = None
                            
                            # Send buffered audio to Dialogflow
                            if len(audio_buffer) > 0:
                                await process_dialogflow_request(audio_data=bytes(audio_buffer))
                                audio_buffer = bytearray() # Clear buffer
                            else:
                                logger.warning("Buffer empty, ignoring silence trigger")
                
                # Max Turn Length Safety
                if is_speaking and turn_start_time and (time.time() - turn_start_time > MAX_TURN_SECONDS):
                    logger.info("Max turn length reached. Forcing turn processing.")
                    is_speaking = False
                    silence_start_time = None
                    turn_start_time = None
                    await process_dialogflow_request(audio_data=bytes(audio_buffer))
                    audio_buffer = bytearray()

            elif data["event"] == "stop":
                logger.info("Stream stopped")
                # await save_call_log() # Removed to prevent double logging (handled in finally block)
                break
                
            elif data["event"] == "mark":
                mark_name = data.get('mark', {}).get('name')
                logger.info(f"Twilio played mark: {mark_name}")
                if mark_name == "agent_response":
                    logger.info("Agent finished speaking. Listening for user...")
                    agent_speaking = False
                    audio_buffer = bytearray() # Clear buffer to avoid processing echo
                    is_speaking = False
                    silence_start_time = None

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected")
    except Exception as e:
        logger.error(f"Error in media stream: {describe_error(e)}")
    finally:
        logger.info("Cleaning up media stream...")
        await save_call_log()
        await session_client.transport.close()

