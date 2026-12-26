import os
from google.cloud import discoveryengine_v1beta as discoveryengine
from google.cloud import dialogflowcx_v3 as dialogflow
from google.api_core.client_options import ClientOptions

# Configuration
PROJECT_ID = os.environ["GCP_PROJECT_ID"]
LOCATION_ID = "northamerica-northeast1" # Dialogflow Location
DATA_STORE_LOCATION = "global" # Vertex AI Search is not available in northamerica-northeast1, using global
DATA_STORE_ID = "clinic-kb-services" # Using the standard ID
DATA_STORE_DISPLAY_NAME = "Clinic Services & Prices"
GCS_URI = f"gs://{PROJECT_ID}-kb/KB_Services_and_Prices.txt"
AGENT_ID = os.environ["DIALOGFLOW_AGENT_ID"]

def setup_data_store_and_link():
    print("Setting up Data Store and Linking to Agent...")
    print(f"Note: Creating Data Store in '{DATA_STORE_LOCATION}' as '{LOCATION_ID}' is not supported for Vertex AI Search.")

    # 1. Create Data Store (Discovery Engine)
    # Note: Data Store creation is often asynchronous and can take time.
    # We use the global endpoint for Data Store management usually, or specific region.
    
    # Use default client options for global
    ds_client = discoveryengine.DataStoreServiceClient()
    
    parent = f"projects/{PROJECT_ID}/locations/{DATA_STORE_LOCATION}/collections/default_collection"
    
    # Check if exists
    request = discoveryengine.GetDataStoreRequest(
        name=f"{parent}/dataStores/{DATA_STORE_ID}"
    )
    try:
        ds = ds_client.get_data_store(request=request)
        print(f"Data Store '{DATA_STORE_ID}' already exists.")
    except Exception:
        print(f"Creating Data Store '{DATA_STORE_ID}'...")
        ds = discoveryengine.DataStore(
            display_name=DATA_STORE_DISPLAY_NAME,
            industry_vertical=discoveryengine.IndustryVertical.GENERIC,
            solution_types=[discoveryengine.SolutionType.SOLUTION_TYPE_CHAT],
            content_config=discoveryengine.DataStore.ContentConfig.CONTENT_REQUIRED,
        )
        operation = ds_client.create_data_store(
            parent=parent,
            data_store=ds,
            data_store_id=DATA_STORE_ID
        )
        ds = operation.result()
        print(f"Data Store created: {ds.name}")

    # 2. Import Documents (GCS)
    doc_client = discoveryengine.DocumentServiceClient()
    import_request = discoveryengine.ImportDocumentsRequest(
        parent=f"{parent}/dataStores/{DATA_STORE_ID}/branches/default_branch",
        gcs_source=discoveryengine.GcsSource(
            input_uris=[GCS_URI],
            data_schema="content" # Treat as unstructured content
        ),
        reconciliation_mode=discoveryengine.ImportDocumentsRequest.ReconciliationMode.INCREMENTAL
    )
    
    print("Importing documents from GCS...")
    operation = doc_client.import_documents(request=import_request)
    response = operation.result()
    print(f"Imported documents: {response}")

    # 3. Link the data store to the agent
    agents_client = dialogflow.AgentsClient(
        client_options=ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    )
    agent = agents_client.get_agent(name=f"projects/{PROJECT_ID}/locations/{LOCATION_ID}/agents/{AGENT_ID}")
    print(f"Linking to Agent: {agent.name}")

    agent.gen_app_builder_settings = dialogflow.Agent.GenAppBuilderSettings(
        engine=f"{parent}/dataStores/{DATA_STORE_ID}"
    )
    agents_client.update_agent(
        request=dialogflow.UpdateAgentRequest(
            agent=agent,
            update_mask={"paths": ["gen_app_builder_settings"]}
        )
    )
    print("Agent updated with Data Store link.")

    print("Setup Complete. Please verify in Console that 'Generative Fallback' is enabled in Agent Settings > Gen AI.")

if __name__ == "__main__":
    setup_data_store_and_link()
