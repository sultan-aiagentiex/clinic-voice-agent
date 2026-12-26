import os
import sys

# Provide dummy values for the required settings so `app.core.config` can be
# imported during tests without real credentials. These are NOT real secrets —
# the tests make no network calls.
os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "test-supabase-key")
os.environ.setdefault("GCP_PROJECT_ID", "test-project")
os.environ.setdefault("DIALOGFLOW_AGENT_ID", "test-agent")
os.environ.setdefault("API_KEY", "test-api-key")

# Ensure the project root (this directory) is importable so `app` resolves
# when running `pytest` from anywhere.
sys.path.insert(0, os.path.dirname(__file__))
