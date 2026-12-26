# Clinic Voice Agent Backend (GCP-Native)

This repository contains the backend logic and infrastructure-as-code for the Clinic Voice Agent, built on **Google Cloud Platform (Dialogflow CX + Cloud Run)**.

## Architecture

*   **Agent Engine:** Dialogflow CX (Conversation State Machine)
*   **Fulfillment:** Python (FastAPI) running on Google Cloud Run
*   **Database:** Supabase (PostgreSQL)
*   **Privacy:** Caller verification, authenticated routes, redacted logs

## Prerequisites

*   Google Cloud Platform Account
*   Supabase Account
*   Docker Desktop
*   Python 3.11 or 3.12 (3.13 removed `audioop`, which the audio code uses)
*   Google Cloud SDK (`gcloud` CLI)

## Setup & Configuration

1.  **Clone the repository**
2.  **Environment Variables:**
    Copy `.env.example` to `.env` and fill in your credentials:
    ```bash
    cp .env.example .env
    ```
    *   `SUPABASE_URL`: Your Supabase Project URL
    *   `SUPABASE_KEY`: Your Supabase Service Role Key (Keep secret!)
    *   `GCP_PROJECT_ID`: Your Google Cloud Project ID
    *   `DIALOGFLOW_AGENT_ID`: Your Dialogflow CX agent ID
    *   `API_KEY`: Generate a strong random string (e.g., `openssl rand -hex 32`)

## Development Setup (Best Practices)

We support both **Conda** and standard **Python venv** workflows.

### Option A: Using Conda (Recommended for Data Science/AI)
If you have Anaconda or Miniconda installed:

```bash
# Create the environment from file
conda env create -f environment.yml

# Activate the environment
conda activate clinic-agent

# Run the server
uvicorn app.main:app --reload
```

### Option B: Using Makefile (Standard Python)
If you have `make` installed (Linux/Mac or Windows with Chocolatey):

```bash
# Setup virtual environment and install dependencies
make setup

# Run the server
make run
```

### Option C: Manual Setup
If you don't have Make or Conda:

```bash
# Create virtual environment
python -m venv .venv

# Activate it
# Windows:
.venv\Scripts\activate
# Mac/Linux:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run server
uvicorn app.main:app --reload
```

## Deployment (Google Cloud Run)

1.  **Authenticate:**
    ```bash
    gcloud auth login
    gcloud config set project [YOUR_PROJECT_ID]
    ```

2.  **Configure runtime env vars:**
    Copy `env.yaml.example` to `env.yaml` and fill in real values. This file
    supplies the Cloud Run environment (Supabase, API key, Twilio token,
    `AUTH_ENFORCE`). It is **gitignored** — never commit real values. The agent
    doesn't exist yet, so leave the example `DIALOGFLOW_AGENT_ID` for now.
    ```bash
    cp env.yaml.example env.yaml
    ```

3.  **Build & Deploy:**
    ```bash
    # Build the container
    gcloud builds submit --tag gcr.io/[YOUR_PROJECT_ID]/clinic-agent

    # Deploy to Cloud Run (Montreal region).
    # --env-vars-file is REQUIRED so env.yaml (incl. TWILIO_AUTH_TOKEN /
    # AUTH_ENFORCE) is actually applied to the revision.
    # --timeout: a call is one long connection, and the default ends it after 5 minutes.
    gcloud run deploy clinic-agent \
      --image gcr.io/[YOUR_PROJECT_ID]/clinic-agent \
      --platform managed \
      --region northamerica-northeast1 \
      --allow-unauthenticated \
      --timeout 3600 \
      --env-vars-file env.yaml # (Or configure IAM for Dialogflow)
    ```
    > On Windows, `scripts/deploy_backend.bat` runs both steps with the correct
    > `--env-vars-file` flag for you.

4.  **Get the URL:**
    Copy the Service URL provided by the deployment command (e.g., `https://clinic-agent-xyz.a.run.app`).

## Agent Provisioning (Dialogflow CX)

1.  **Run the Provisioning Script:**
    This script creates the agent and registers the backend webhook. The other
    scripts add the tools and the playbook; see [`scripts/README.md`](scripts/README.md).
    ```bash
    pip install -r scripts/requirements.txt
    export GCP_PROJECT_ID=[YOUR_PROJECT_ID] SERVICE_URL=[YOUR_CLOUD_RUN_URL]
    python scripts/provision_agent.py
    ```
    Put the agent ID it prints in `env.yaml`, then deploy again.

2.  **Turn on webhook authentication:**
    *   Go to the Dialogflow CX Console and select the created agent.
    *   Go to **Manage > Webhooks** and open `ClinicWebhook`.
    *   Set **Authentication** to **Service agent token → ID token** (Google OIDC), then save.

> **Authentication model:** Dialogflow→backend requests (`/api/webhook`,
> `/api/tools/*`) are verified via the Google OIDC ID token above; Twilio→backend
> calls are verified via `X-Twilio-Signature`, and their audio stream via a
> single-use token; `/health` is open. When setting up a new environment, use
> `AUTH_ENFORCE=false` (log-only) to read the token's audience and service account
> from the logs, then set `AUTH_ENFORCE=true`, which is the default.
> See [Security & known limitations](#security--known-limitations).

## Security & known limitations

**Authentication model.** The service is deployed `--allow-unauthenticated` at the
Cloud Run layer because Twilio (which cannot send a Google identity token) must be
able to reach it. Authentication is therefore enforced **per-route, in the app**:

| Route | Caller | How it's authenticated |
|-------|--------|------------------------|
| `/api/webhook`, `/api/tools/*` | Dialogflow CX | Google **OIDC ID token** ("Service agent token → ID token") verified in `app/core/security.py` |
| `/api/twilio/voice` | Twilio | `X-Twilio-Signature` HMAC validated with `TWILIO_AUTH_TOKEN` |
| `/api/twilio/media-stream` | Twilio | Single-use token issued by `/voice`, valid for 2 minutes and bound to one call and number |
| `/health` | Cloud Run probes | Open by design |

**Closed by default.** `AUTH_ENFORCE` is `true` unless set otherwise, and a missing
`TWILIO_AUTH_TOKEN` or `DIALOGFLOW_SA_EMAIL` refuses requests instead of skipping
the check. `AUTH_ENFORCE=false` is a *log-only* mode for setting up a new
environment. The audio stream token is required in both modes.

**Caller verification.** Finding a patient, finding an appointment and cancelling
one all need the phone number **and** the full name to match
(`find_verified_patients` in `app/services/patient_service.py`).

**Known limitations.**

*   Phone number plus full name is basic verification. Someone who knows both can
    still pass; a code sent by text message or a date of birth would be stronger.
*   A stream token is remembered as used per instance, so with several instances a
    stolen token could be reused elsewhere until it expires (2 minutes).
*   Two callers booking the same slot at the same instant are stopped by a database
    rule, `appointments_no_overlap`. It comes from the dashboard project's
    migrations, so a database built another way needs it too.
*   There is no rate limit on calls or failed verifications.
*   The clinic doesn't send text or email confirmations.

## Privacy Notes

*   **Logs:** Names, transcripts and request bodies are not logged. `app/core/logging.py` also masks phone numbers, emails and health card numbers.
*   **Call transcripts** are stored in the database (`calls` table) for the clinic's staff.
*   **Location:** Cloud Run and Dialogflow are configured for `northamerica-northeast1` (Montreal). The knowledge base, which holds only services and prices, uses a `global` data store.
*   This project has not been audited for PIPEDA/PHIPA compliance.
