import os
from google.cloud import dialogflowcx_v3 as dialogflow
from google.api_core.client_options import ClientOptions

# Configuration
PROJECT_ID = os.environ["GCP_PROJECT_ID"]
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = os.environ["DIALOGFLOW_AGENT_ID"]

def train_flow():
    client_options = ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    flows_client = dialogflow.FlowsClient(client_options=client_options)
    
    # The default start flow always has this ID
    flow_path = f"projects/{PROJECT_ID}/locations/{LOCATION_ID}/agents/{AGENT_ID}/flows/00000000-0000-0000-0000-000000000000"
    
    print(f"Training flow: {flow_path}")
    request = dialogflow.TrainFlowRequest(name=flow_path)
    
    # Start the long-running operation
    operation = flows_client.train_flow(request=request)
    
    print("Training started... this may take a minute.")
    # Wait for the operation to complete
    response = operation.result()
    print("Training completed successfully.")

if __name__ == "__main__":
    train_flow()
