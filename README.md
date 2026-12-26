# 🏥 Clinic Voice Agent

An AI voice agent that answers a clinic's phone line and handles
appointments end-to-end — **booking, rescheduling, cancelling, and patient
lookup** — through natural spoken conversation. Built GCP-native on
**Dialogflow CX + Cloud Run**, with **Supabase** as the system of record and
**Twilio** for telephony.

Designed with Canadian clinics in mind: the backend and the Dialogflow agent run
in Google's **Montreal (`northamerica-northeast1`) region**, callers are verified
before any patient data is used, and personal data is kept out of the logs. It is
a portfolio project and has not been audited for PIPEDA/PHIPA compliance.

---

## What it does

A patient calls the clinic's number and talks to "Kim", the AI scheduling
assistant:

- 📞 **Answers calls** over Twilio voice with real-time speech-to-text / text-to-speech
- 🧠 **Understands intent** via a Dialogflow CX playbook (book / reschedule / cancel / new patient)
- 👤 **Verifies the caller** by phone number and full name before using their record
- 📅 **Checks live availability** against doctor schedules and books the slot
- 📝 **Registers new patients** into the database mid-call when no record is found
- 🚨 **Records emergencies and visit reasons** so staff see them in the dashboard
- 🔒 **Protects patient data** — every caller and service is authenticated, and logs are redacted

---

## Architecture

```
   Patient call
        │
        ▼
┌──────────────┐     ┌──────────────────────┐     ┌────────────────┐
│    TWILIO    │────▶│   DIALOGFLOW CX      │────▶│  FASTAPI on    │
│  (telephony) │     │  (NLU + playbook +   │     │  CLOUD RUN     │
│  voice/STT/  │◀────│   STT/TTS)           │◀────│  (fulfillment) │
│  TTS stream  │     └──────────────────────┘     └───────┬────────┘
└──────────────┘                                          │
                                                          ▼
                              ┌───────────────┐   ┌────────────────┐
                              │   SUPABASE    │   │ CLOUD LOGGING  │
                              │ (PostgreSQL)  │   │ PII-redacted   │
                              │ patients /    │   │ audit trail    │
                              │ doctors /     │   └────────────────┘
                              │ appointments  │
                              └───────────────┘
```

A more detailed breakdown lives in [`docs/architecture/OVERVIEW.md`](docs/architecture/OVERVIEW.md).

## Companion dashboard

The system's admin interface lives in [clinic-voice-agent-dashboard](https://github.com/sultan-aiagentiex/clinic-voice-agent-dashboard) — a bilingual (EN/FR) admin dashboard with call logs and AI transcripts, drag-and-drop scheduling, and Supabase Auth + RLS.

## Tech stack

| Layer | Technology |
|-------|------------|
| Telephony | Twilio (voice + WebSocket media streams) |
| Conversation AI | Google Dialogflow CX — playbook-based agent |
| Agent LLM | Gemini (chosen in Dialogflow CX) |
| Backend | Python 3.11 · FastAPI · Uvicorn |
| Hosting | Google Cloud Run (Montreal region) |
| Database | Supabase (PostgreSQL) |
| Knowledge base | Vertex AI Search data store (services & prices) |
| Observability | Google Cloud Logging with PII redaction |

## Design decisions

**Playbook-first, not page-flow.** The agent was first built with Dialogflow
CX's classic page/intent state machine (fixed pages, form parameters, explicit
transition routes). That proved brittle for open-ended scheduling
conversations — every new phrasing meant another route. The design pivoted to
a **single generative playbook** ("Kim") driven by Gemini that calls backend
tools, which collapsed dozens of hand-wired pages into one prompt-and-tools
definition and made the conversation far more natural. The `scripts/` folder
reflects the final playbook design; the page-flow scaffolding was retired.

**The model never decides who a caller is.** A phone number is easy to know, so it
doesn't identify anyone by itself. The backend, not the prompt, checks that the
phone number and full name match, and it checks again on every search and
cancellation. A wrong name and an unknown number get the same answer, so the agent
can't be used to find out who is a patient.

**One signed call, one audio stream.** Twilio signs the incoming call but not the
audio WebSocket. The signed request therefore issues a short-lived, single-use
token bound to that call and number, and the WebSocket does nothing until it
checks out.

**Personal data stays out of the logs.** Transcripts, names and request bodies are
not logged. Phone numbers, emails and health card numbers are also masked by the
log formatter as a safety net.

## Repository layout

```
.
├── gcp-clinic-agent/        # The backend service + provisioning tooling
│   ├── app/                 # FastAPI application
│   │   ├── api/             #   Routers: webhook, tools, twilio
│   │   ├── core/            #   Config, logging (PII redaction), security
│   │   ├── db/              #   Supabase client
│   │   ├── services/        #   Business logic (appointments, patients)
│   │   └── schemas/         #   Pydantic models
│   ├── scripts/             # Infra-as-code: provision the Dialogflow CX agent
│   ├── tests/               # Pytest unit tests (no credentials required)
│   └── Dockerfile
├── docs/                    # Architecture, API, business-rule, and data docs
└── reference/              # DB schema + knowledge-base source
```

## Quickstart (local)

```bash
cd gcp-clinic-agent

# 1. Configure
cp .env.example .env        # then fill in your own values

# 2. Install
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Run
uvicorn app.main:app --reload
# Health check: GET http://localhost:8000/health
```

### Tests

```bash
cd gcp-clinic-agent
pip install -r requirements-dev.txt
pytest
```

The tests cover caller verification, authentication, log privacy, booking and
date handling. They run **without any Twilio / Dialogflow / Supabase credentials**.
Use Python 3.11 or 3.12: the audio code needs `audioop`, which 3.13 removed.

## Deployment & agent provisioning

- **Deploy the backend** to Cloud Run — see [`gcp-clinic-agent/README.md`](gcp-clinic-agent/README.md).
- **Provision the Dialogflow CX agent** programmatically — see the run order in
  [`gcp-clinic-agent/scripts/README.md`](gcp-clinic-agent/scripts/README.md).

## Documentation

The [`docs/`](docs/) folder contains deeper references:

- [`architecture/OVERVIEW.md`](docs/architecture/OVERVIEW.md) — full system architecture
- [`architecture/DATA_FLOW.md`](docs/architecture/DATA_FLOW.md) — request/response flow
- [`api/`](docs/api/) — webhook, tools, and Twilio API contracts
- [`business_rules/`](docs/business_rules/) — availability, timezone, phone-normalization rules
- [`conversation/PLAYBOOK.md`](docs/conversation/PLAYBOOK.md) — the agent playbook design

## License

© 2026 AI Agentiex. All rights reserved.
