import os
from google.cloud import dialogflowcx_v3 as dialogflow
from google.api_core.client_options import ClientOptions

# Configuration
PROJECT_ID = os.environ["GCP_PROJECT_ID"]
LOCATION_ID = "northamerica-northeast1" # Montreal (Compliance)
AGENT_DISPLAY_NAME = "Clinic Voice Agent"
SERVICE_URL = os.environ["SERVICE_URL"].rstrip("/")  # The backend's Cloud Run address
WEBHOOK_URL = f"{SERVICE_URL}/api/webhook"

def create_agent():
    client_options = ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    agents_client = dialogflow.AgentsClient(client_options=client_options)
    
    parent = f"projects/{PROJECT_ID}/locations/{LOCATION_ID}"
    
    agent = dialogflow.Agent(
        display_name=AGENT_DISPLAY_NAME,
        default_language_code="en",
        time_zone="America/Toronto",
        # Off: these logs would keep what callers say, including names and phone numbers
        enable_stackdriver_logging=False,
    )

    request = dialogflow.CreateAgentRequest(
        parent=parent,
        agent=agent,
    )

    response = agents_client.create_agent(request=request)
    print(f"Agent Created: {response.name}")
    return response.name

def create_webhook(agent_name, display_name, url):
    webhooks_client = dialogflow.WebhooksClient(
        client_options=ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    )

    webhook = dialogflow.Webhook(
        display_name=display_name,
        generic_web_service=dialogflow.Webhook.GenericWebService(
            uri=url,
        ),
    )

    request = dialogflow.CreateWebhookRequest(
        parent=agent_name,
        webhook=webhook,
    )

    response = webhooks_client.create_webhook(request=request)
    print(f"Webhook Created: {response.name}")
    return response.name

if __name__ == "__main__":
    print("Provisioning Dialogflow CX Agent...")
    
    # 1. Create Agent
    agent_id = create_agent()

    # 2. Create Webhook
    create_webhook(agent_id, "ClinicWebhook", WEBHOOK_URL)

    print(f"Set DIALOGFLOW_AGENT_ID to {agent_id.split('/')[-1]}")
    print("Agent Provisioning Complete. You can now view it in the Dialogflow CX Console.")
