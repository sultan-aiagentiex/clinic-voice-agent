from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    SUPABASE_URL: str
    SUPABASE_KEY: str
    GCP_PROJECT_ID: str
    DIALOGFLOW_AGENT_ID: str
    API_KEY: str
    TWILIO_AUTH_TOKEN: str = ""
    LOG_LEVEL: str = "INFO"
    # Serves /docs, /redoc and /openapi.json. Off by default so that a deployed
    # service doesn't publish its list of routes; turn it on for local work.
    ENABLE_API_DOCS: bool = False
    # Comma-separated list of websites that may call the API from a browser. None by
    # default: the clients (Dialogflow CX, Twilio) are servers, which CORS doesn't affect.
    ALLOWED_ORIGINS: str = ""

    # --- Authentication (see app/core/security.py) ---
    # On by default: unauthenticated requests are rejected. Setting it to False
    # runs auth in LOG-ONLY mode, which is only for confirming the OIDC audience
    # and service-account email from logs when setting up a new environment.
    AUTH_ENFORCE: bool = True
    # Service base URL. The Dialogflow OIDC token's audience is per-endpoint
    # (e.g. <base>/api/tools/book-appointment), so the token's audience must
    # START WITH this value. Empty disables the audience check.
    OIDC_AUDIENCE: str = ""
    # Expected service-account email in the Dialogflow OIDC token (the Dialogflow
    # service agent). Required while AUTH_ENFORCE is True: any Google account can obtain
    # a valid ID token, so without this the caller's identity is unknown.
    DIALOGFLOW_SA_EMAIL: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
