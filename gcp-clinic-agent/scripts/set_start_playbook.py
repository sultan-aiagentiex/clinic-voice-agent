import os
from google.cloud import dialogflowcx_v3beta1 as dialogflow
from google.api_core.client_options import ClientOptions

# Configuration
PROJECT_ID = os.environ["GCP_PROJECT_ID"]
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = os.environ["DIALOGFLOW_AGENT_ID"]

def restore_start_playbook():
    client_options = ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    agents_client = dialogflow.AgentsClient(client_options=client_options)
    playbooks_client = dialogflow.PlaybooksClient(client_options=client_options)
    
    parent = f"projects/{PROJECT_ID}/locations/{LOCATION_ID}/agents/{AGENT_ID}"
    
    # 1. Find the new Playbook ID
    print("Searching for Playbook_BookAppointment...")
    playbooks = list(playbooks_client.list_playbooks(parent=parent))
    target_playbook = next((p for p in playbooks if p.display_name == "Playbook_BookAppointment"), None)
    
    if not target_playbook:
        print("Playbook not found! Did create_playbook.py run successfully?")
        return

    print(f"Found playbook: {target_playbook.name}")
    
    # 2. Update the Agent
    agent_name = f"projects/{PROJECT_ID}/locations/{LOCATION_ID}/agents/{AGENT_ID}"
    agent = agents_client.get_agent(name=agent_name)
    
    print(f"Setting start playbook to: {target_playbook.name}")
    agent.start_playbook = target_playbook.name
    
    # Clear start_flow if it was set (Agent can have only one start)
    # agent.start_flow = ""
    
    agents_client.update_agent(agent=agent, update_mask={"paths": ["start_playbook"]})
    print("Agent updated successfully.")

if __name__ == "__main__":
    restore_start_playbook()
