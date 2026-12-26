---
project: clinic-voice-agent
version: 1.0.0
region: northamerica-northeast1
---

# System Architecture Overview

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              PATIENT CALLS                                   │
└─────────────────────────────────┬───────────────────────────────────────────┘
                                  │
                                  ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           TWILIO (TELEPHONY)                                │
│  • Canadian phone number                                                     │
│  • Voice call handling                                                       │
│  • WebSocket media streaming                                                │
└─────────────────────────────────┬───────────────────────────────────────────┘
                                  │ Real-time audio
                                  ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                      FASTAPI BACKEND (Cloud Run)                            │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐             │
│  │  /api/twilio/*  │  │  /api/webhook   │  │  /api/tools/*   │             │
│  │                 │  │                 │  │                 │             │
│  │ Voice WebSocket │  │ Dialogflow CX   │  │ REST API for    │             │
│  │ Silence detect  │  │ fulfillment     │  │ tools           │             │
│  │ Audio buffering │  │ routing         │  │                 │             │
│  └────────┬────────┘  └────────┬────────┘  └────────┬────────┘             │
│           │                    │                    │                       │
│           ▼                    ▼                    ▼                       │
│  ┌────────────────────────────────────────────────────────────┐            │
│  │                    SERVICES LAYER                          │            │
│  │  ┌──────────────────┐    ┌──────────────────┐             │            │
│  │  │appointment_service│    │ patient_service  │             │            │
│  │  │                  │    │                  │             │            │
│  │  │ • book_appt      │    │ • create_patient │             │            │
│  │  │ • search_appt    │    │ • search_client  │             │            │
│  │  │ • cancel_appt    │    │                  │             │            │
│  │  │ • find_dates     │    └──────────────────┘             │            │
│  │  │ • get_slots      │                                     │            │
│  │  └──────────────────┘                                     │            │
│  └────────────────────────────────────────────────────────────┘            │
│                               │                                             │
│  Region: northamerica-northeast1 (Montreal)                                │
└───────────────────────────────┼─────────────────────────────────────────────┘
                                │
        ┌───────────────────────┼───────────────────────┐
        │                       │                       │
        ▼                       ▼                       ▼
┌───────────────┐    ┌───────────────────┐    ┌───────────────┐
│  DIALOGFLOW   │    │     SUPABASE      │    │ CLOUD LOGGING │
│      CX       │    │   (PostgreSQL)    │    │               │
│               │    │                   │    │ • Audit logs  │
│ • NLU/Intent  │    │ • patients        │    │ • PII redact  │
│ • Playbook    │    │ • doctors         │    │               │
│ • TTS/STT     │    │ • appointments    │    │               │
│ • Webhooks    │    │ • availability    │    │               │
│               │    │ • calls           │    │               │
└───────────────┘    └───────────────────┘    └───────────────┘
```

## Component Details

### 1. Twilio (Telephony Layer)

**Purpose**: Handle inbound voice calls from patients.

| Feature | Implementation |
|---------|----------------|
| Phone Number | Canadian toll-free or local |
| Protocol | SIP → WebSocket Media Streams |
| Audio Format | mulaw 8kHz |
| Direction | Bidirectional real-time |

**Integration Points**:
- Webhook: `/api/twilio/voice` (call initiation)
- WebSocket: `/api/twilio/media-stream` (audio streaming)

### 2. FastAPI Backend (Application Layer)

**Purpose**: Business logic, API handling, and integration orchestration.

**Deployment**:
- Platform: Google Cloud Run
- Region: `northamerica-northeast1` (Montreal)
- Container: Python 3.11 + uvicorn
- Scaling: Auto-scaling based on traffic

**API Routers**:

| Router | Path | Purpose |
|--------|------|---------|
| Twilio | `/api/twilio/*` | Voice call handling |
| Webhook | `/api/webhook` | Dialogflow fulfillment |
| Tools | `/api/tools/*` | REST API for agents |
| Health | `/health` | Health check endpoint |

**Services**:

| Service | Responsibilities |
|---------|-----------------|
| `appointment_service` | Booking, cancellation, availability |
| `patient_service` | Registration, lookup |
| `utils` | Phone normalization, param extraction |

### 3. Dialogflow CX (Conversation Layer)

**Purpose**: Natural language understanding and conversation management.

**Configuration**:
- Project: `your-gcp-project-id`
- Location: `northamerica-northeast1`
- Agent ID: `your-dialogflow-agent-id`
- Language: `en-US`

**Features Used**:
- Intent recognition
- Entity extraction
- Playbook-based flows
- Text-to-speech (TTS)
- Speech-to-text (STT)
- Webhook integration

**Tools Registered**:
- `findAvailableDates`
- `getSlotsForDay`
- `bookAppointment`
- `searchPatient`
- `createPatient`
- `searchAppointment`
- `cancelAppointment`
- `searchDoctor`

### 4. Supabase (Data Layer)

**Purpose**: Persistent storage for all application data.

**Database**: PostgreSQL

**Tables**:
| Table | Purpose |
|-------|---------|
| `patients` | Patient profiles |
| `doctors` | Doctor information |
| `appointments` | Scheduled appointments |
| `doctor_availability` | Weekly schedules |
| `doctor_exceptions` | Days off, vacations |
| `calls` | Call transcripts |

**Features**:
- Row-level security (RLS)
- Real-time subscriptions (future)
- Auto-generated APIs

### 5. Cloud Logging (Observability)

**Purpose**: Audit logging and monitoring.

**Features**:
- Plain-text logs written to stdout
- PII redaction (phone, email, OHIP); names and transcripts are not logged
- Request/response timing
- Error tracking

## Data Location & Privacy

This project has not been audited for PIPEDA/PHIPA compliance.

| Topic | Implementation |
|-------|----------------|
| Backend and agent | Cloud Run and Dialogflow CX in `northamerica-northeast1` (Montreal) |
| Knowledge base | `global` data store; holds only services and prices, no patient data |
| Telephony | Twilio carries the call audio |
| Caller verification | Phone number and full name must both match |
| Logs | Personal data is not logged; phone, email and OHIP patterns are masked |
| Call transcripts | Stored in the `calls` table for clinic staff |

### Security Measures

| Layer | Protection |
|-------|------------|
| Dialogflow → backend | Google OIDC ID-token verification (service agent token) |
| Twilio → backend (call) | `X-Twilio-Signature` request-signature validation |
| Twilio → backend (audio) | Single-use token issued by `/voice`, bound to the call and number |
| Database | Row-Level Security; backend uses the secret key server-side |
| Network | HTTPS/WSS only |
| Secrets | Environment variables (never committed, excluded from the image) |

## Infrastructure

### Google Cloud Resources

| Resource | Purpose |
|----------|---------|
| Cloud Run | Backend hosting |
| Dialogflow CX | Conversation AI |
| Cloud Logging | Log aggregation |
| Container Registry | Docker images |

### Environment Variables

| Variable | Service |
|----------|---------|
| `SUPABASE_URL` | Backend |
| `SUPABASE_KEY` | Backend |
| `GCP_PROJECT_ID` | Backend |
| `DIALOGFLOW_AGENT_ID` | Backend |
| `API_KEY` | Backend |
| `TWILIO_AUTH_TOKEN` | Backend |
| `DIALOGFLOW_SA_EMAIL` | Backend |
| `OIDC_AUDIENCE` | Backend (recommended) |
| `AUTH_ENFORCE` | Backend (default `true`) |

## Scalability

### Auto-Scaling Configuration

```yaml
# Cloud Run settings
min_instances: 0
max_instances: 100
concurrency: 80
cpu: 1
memory: 512Mi
timeout: 3600s
```

### Bottlenecks & Mitigations

| Bottleneck | Mitigation |
|------------|------------|
| Dialogflow rate limits | Retry with backoff |
| Supabase connections | Connection pooling |
| Audio processing | Async processing |
| Cold starts | Min instances > 0 for production |

## Monitoring

### Health Check

```
GET /health
Response: {"status": "healthy", "service": "clinic-agent-backend"}
```

### Key Metrics

| Metric | Source |
|--------|--------|
| Request latency | Cloud Run |
| Error rate | Cloud Logging |
| Call duration | Supabase calls table |
| Booking success rate | Custom logging |

## Deployment

### Build & Deploy

```bash
# Build
gcloud builds submit --tag gcr.io/your-gcp-project-id/clinic-agent

# Deploy
gcloud run deploy clinic-agent \
  --image gcr.io/your-gcp-project-id/clinic-agent \
  --region northamerica-northeast1 \
  --platform managed \
  --allow-unauthenticated \
  --env-vars-file env.yaml
```

Deployment is manual; there is no CI/CD pipeline. When the tools or the playbook
change, also run `scripts/create_dialogflow_tools.py` and `scripts/create_playbook.py`
**before** deploying the backend, so the agent sends the fields the backend expects.
