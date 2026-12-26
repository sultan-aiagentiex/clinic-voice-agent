---
project: clinic-voice-agent
version: 1.0.0
last_updated: 2026-01-28
primary_language: python
framework: fastapi
database: supabase
integrations:
  - dialogflow_cx
  - twilio
  - supabase
timezone: America/Toronto
region: northamerica-northeast1
---

# Clinic Voice Agent - AI Agent Context

## Quick Overview

Voice-based appointment scheduling system for a medical clinic in Canada. Patients call via Twilio, Dialogflow CX handles conversation/NLU, FastAPI backend manages business logic, Supabase (PostgreSQL) stores data.

**Privacy**: Patient data. Verify callers by phone and full name (`find_verified_patients`), and never log names, transcripts or request bodies. The backend and Dialogflow run in the Montreal region.

## Tech Stack

| Component | Technology | Purpose |
|-----------|------------|---------|
| Voice/Telephony | Twilio | Inbound calls, WebSocket media streaming |
| NLU/Conversation | Dialogflow CX | Intent recognition, conversation state |
| Backend | FastAPI (Python 3.11) | Business logic, webhooks, API |
| Database | Supabase (PostgreSQL) | Patients, doctors, appointments |
| Deployment | Google Cloud Run | Container hosting |
| Region | northamerica-northeast1 | Montreal |

## Key Entry Points

| Task | Primary File | Documentation |
|------|--------------|---------------|
| API initialization | `gcp-clinic-agent/app/main.py` | [OVERVIEW.md](docs/architecture/OVERVIEW.md) |
| Appointment logic | `gcp-clinic-agent/app/services/appointment_service.py` | [APPOINTMENT_SERVICE.md](docs/services/APPOINTMENT_SERVICE.md) |
| Patient logic | `gcp-clinic-agent/app/services/patient_service.py` | [PATIENT_SERVICE.md](docs/services/PATIENT_SERVICE.md) |
| Tool endpoints | `gcp-clinic-agent/app/api/tools.py` | [TOOLS_API.md](docs/api/TOOLS_API.md) |
| Dialogflow webhook | `gcp-clinic-agent/app/api/webhook.py` | [WEBHOOK_API.md](docs/api/WEBHOOK_API.md) |
| Voice calls | `gcp-clinic-agent/app/api/twilio.py` | [TWILIO_API.md](docs/api/TWILIO_API.md) |
| Database client | `gcp-clinic-agent/app/db/supabase_client.py` | [SCHEMA.yaml](docs/data/SCHEMA.yaml) |
| Playbook definition | `gcp-clinic-agent/scripts/create_playbook.py` | [PLAYBOOK.md](docs/conversation/PLAYBOOK.md) |

## Critical Business Rules

| Rule | Value | Details |
|------|-------|---------|
| **Timezone** | `America/Toronto` | All user-facing times in EST/EDT. Database stores UTC. |
| **Phone Format** | E.164 (`+1XXXXXXXXXX`) | Normalized before storage. See [PHONE_NORMALIZATION.md](docs/business_rules/PHONE_NORMALIZATION.md) |
| **Slot Duration** | 30 minutes | Fixed. All appointments same length. |
| **Day of Week** | `(weekday+1) % 7` | Sunday=0 convention in DB. Python Monday=0. |
| **Max Lookahead** | 8 weeks | Availability search limit. |
| **Default Search Range** | 7 days | For `find_available_dates`. |

## API Endpoints

### Webhook (Dialogflow CX)
```
POST /api/webhook
```
Routes by `fulfillmentInfo.tag`:
- `book_appointment` → Book new appointment
- `search_appointment` → Find patient's appointments
- `cancel_appointment` → Cancel appointment
- `create_client` → Register new patient
- `search_client` → Look up patient by phone

### Tools (REST API)
```
POST /api/tools/find-available-dates    # Scan availability windows
POST /api/tools/get-slots-for-day       # Get specific time slots
POST /api/tools/book-appointment        # Create appointment
POST /api/tools/search-appointment      # Find appointments
POST /api/tools/cancel-appointment      # Cancel appointment
POST /api/tools/create-patient          # Register patient
POST /api/tools/search-patient          # Look up patient
POST /api/tools/search-doctor           # Find doctor by name
```

### Voice (Twilio)
```
POST /api/twilio/voice          # Incoming call handler (returns TwiML)
WS   /api/twilio/media-stream   # Real-time audio WebSocket
```

## Database Tables

| Table | Purpose | Key Fields |
|-------|---------|------------|
| `patients` | Patient profiles | id, first_name, last_name, phone |
| `doctors` | Doctor profiles | id, first_name, last_name, status |
| `appointments` | Scheduled appointments | patient_id, doctor_id, appointment_datetime, status |
| `doctor_availability` | Weekly schedules | doctor_id, day_of_week, start_time, end_time |
| `doctor_exceptions` | Days off/vacations | doctor_id, exception_date |
| `calls` | Call transcripts | caller_name, duration, transcript |

Full schema: [SCHEMA.yaml](docs/data/SCHEMA.yaml)

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SUPABASE_URL` | Yes | Supabase project URL |
| `SUPABASE_KEY` | Yes | Supabase service role key |
| `GCP_PROJECT_ID` | Yes | Google Cloud project ID |
| `DIALOGFLOW_AGENT_ID` | Yes | Dialogflow CX agent ID |
| `API_KEY` | Yes | Random secret used to sign the call audio tokens |
| `TWILIO_AUTH_TOKEN` | Yes | Twilio signature validation; calls are refused without it |
| `DIALOGFLOW_SA_EMAIL` | Yes | Expected Dialogflow service agent; tools are refused without it |
| `OIDC_AUDIENCE` | No | Service base URL the Dialogflow token must be for |
| `AUTH_ENFORCE` | No | Default `true`; `false` is log-only, for setup |
| `ENABLE_API_DOCS` | No | `true` shows the FastAPI docs pages; keep it off in production |
| `LOG_LEVEL` | No | Logging level (default: INFO) |

## Code Patterns

### Getting Session Parameters
```python
session_params = payload.get("sessionInfo", {}).get("parameters", {})
value = session_params.get("param_name")

# Or use helper:
from app.services.utils import get_param
value = get_param(payload, "param_name")  # Checks Session > Page > Intent
```

### Returning Webhook Responses
```python
return {
    "fulfillmentResponse": {
        "messages": [{"text": {"text": ["Message to user"]}}]
    },
    "sessionInfo": {
        "parameters": {
            "key": "value"  # Persists to next turn
        }
    }
}
```

### Database Queries
```python
from app.db.supabase_client import get_supabase
supabase = get_supabase()

# Select
result = supabase.table("patients").select("*").eq("phone", phone).execute()

# Insert
result = supabase.table("appointments").insert(data).execute()

# Update
result = supabase.table("appointments").update({"status": "cancelled"}).eq("id", id).execute()
```

### Timezone Conversion
```python
import pytz
CLINIC_TIMEZONE = pytz.timezone('America/Toronto')

# User input → UTC for storage
dt_naive = dt.replace(tzinfo=None)  # Strip any TZ
dt_local = CLINIC_TIMEZONE.localize(dt_naive)  # Treat as Toronto time
dt_utc = dt_local.astimezone(pytz.utc)  # Convert to UTC

# UTC from DB → Toronto for display
dt_utc = parse(appointment['appointment_datetime'])
dt_local = dt_utc.astimezone(CLINIC_TIMEZONE)
```

## Common Tasks

| Task | Documentation |
|------|---------------|
| Add a new tool endpoint | [TOOLS_API.md](docs/api/TOOLS_API.md) |
| Modify availability logic | [AVAILABILITY.md](docs/business_rules/AVAILABILITY.md) |
| Understand conversation flow | [PLAYBOOK.md](docs/conversation/PLAYBOOK.md) |
| Debug timezone issues | [TIMEZONE.md](docs/business_rules/TIMEZONE.md) |
| Test booking scenarios | [SCENARIOS.yaml](docs/testing/SCENARIOS.yaml) |

## Directory Structure

```
clinic-voice-agent/
├── AGENTS.md                    # This file (AI agent entry point)
├── docs/                        # Documentation
│   ├── _index.yaml             # Doc registry
│   ├── api/                    # API documentation
│   ├── architecture/           # System design
│   ├── business_rules/         # Business logic
│   ├── conversation/           # Dialogflow flows
│   ├── data/                   # Schema & samples
│   ├── services/               # Service documentation
│   └── testing/                # Test scenarios
├── gcp-clinic-agent/           # Main application
│   ├── app/
│   │   ├── api/               # FastAPI routers
│   │   ├── core/              # Config, logging, security
│   │   ├── db/                # Database client
│   │   ├── schemas/           # Pydantic models
│   │   ├── services/          # Business logic
│   │   └── main.py            # App initialization
│   ├── scripts/               # Provisioning scripts
│   ├── Dockerfile
│   ├── Makefile
│   └── requirements.txt
└── reference/                  # Reference documents (DB schema, knowledge base)
```

## Dialogflow CX Configuration

| Setting | Value |
|---------|-------|
| Project ID | `your-gcp-project-id` |
| Location | `northamerica-northeast1` |
| Agent ID | `your-dialogflow-agent-id` |
| Language | `en-US` |
| Webhook Auth | Service agent token → ID token (Google OIDC) |

## Voice Call Flow

```
Patient calls Twilio number
        ↓
POST /api/twilio/voice (validates signature, returns TwiML with a stream token)
        ↓
WebSocket upgrade to /api/twilio/media-stream (checks the token)
        ↓
Audio chunks received (mulaw 8kHz)
        ↓
Silence detection (RMS > 500, 1.2s silence)
        ↓
Audio sent to Dialogflow CX (detect_intent)
        ↓
Dialogflow matches intent, calls webhook if needed
        ↓
POST /api/webhook (tag-based routing)
        ↓
Service processes request, returns response
        ↓
Dialogflow generates TTS audio
        ↓
Audio streamed back via WebSocket (20ms frames)
        ↓
Patient hears response
```

## Quick Reference: Function Signatures

### Appointment Service
```python
async def book_appointment(payload: Dict) -> Dict
async def search_appointment(payload: Dict) -> Dict
async def cancel_appointment(payload: Dict) -> Dict
async def find_available_dates(payload: Dict) -> Dict
async def get_slots_for_day(payload: Dict) -> Dict
async def search_doctor(payload: Dict) -> Dict
```

### Patient Service
```python
async def create_patient(payload: Dict) -> Dict
async def search_client(payload: Dict) -> Dict
```

### Utilities
```python
def get_param(payload: Dict, param_name: str) -> Any
def normalize_phone_canada(phone: Any) -> str
def parse_dialogflow_datetime(dt_value: Any) -> datetime
```
