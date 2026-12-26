# Provisioning Scripts

Infrastructure-as-code for the Dialogflow CX agent and its Google Cloud
resources. These scripts provision the conversational agent programmatically
rather than clicking through the console — so the agent is reproducible.

> **Prerequisites:** authenticate first with `gcloud auth login` and
> `gcloud auth application-default login`, and set
> the `GCP_PROJECT_ID` environment variable (see the project
> [README](../README.md)). Install `scripts/requirements.txt`,
> and run the scripts from the `gcp-clinic-agent` folder. Steps 1, 4 and 7 need
> `SERVICE_URL`, the backend's Cloud Run address. The steps after step 1 need
> `DIALOGFLOW_AGENT_ID`, which step 1 prints.

## Run order

Run these in sequence to stand up the agent from scratch:

| # | Script | What it does |
|---|--------|--------------|
| 1 | `provision_agent.py` | Creates the Dialogflow CX agent, registers the backend webhook and prints the agent ID |
| 2 | `upload_kb_txt.py` | Uploads the services/prices knowledge base to the `<project>-kb` bucket, which must already exist |
| 3 | `setup_data_store.py` | Creates a Vertex AI Search data store from the KB and links it for generative fallback |
| 4 | `create_dialogflow_tools.py` | Registers the 8 clinic tools (OpenAPI schema) as the `ClinicTools` tool |
| 5 | `create_playbook.py` | Builds the "Kim" assistant playbook and links it to `ClinicTools` |
| 6 | `set_start_playbook.py` | Sets the playbook as the agent's start resource |
| 7 | `setup_twilio_webhook.py` | Prints how to point the Twilio number at the backend |
| 8 | `train_agent.py` | Triggers training of the agent's start flow |

The backend and the agent need each other's address, so deploy twice: first with
any text as `DIALOGFLOW_AGENT_ID`, then again with the real ID after step 1. For
later changes, run steps 4 and 5 before deploying a backend that needs new fields.

Deploy the FastAPI backend separately with `deploy_backend.bat`, run from the
repository root after creating the `clinic-repo` Artifact Registry repository (or the
`gcloud run deploy` command in the [README](../README.md)).

> **Note:** each step uses what the one before it made, so keep the order.
