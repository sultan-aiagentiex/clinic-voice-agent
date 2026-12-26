from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.api import webhook, tools, twilio
from app.core.config import settings
from app.core.security import verify_dialogflow_oidc
from app.core.logging import configure_logging
import logging
import time

# Configure Logging with PII Redaction
configure_logging()
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Clinic Voice Agent Backend",
    description="GCP Cloud Run service for Dialogflow CX fulfillment",
    version="1.0.0",
    docs_url="/docs" if settings.ENABLE_API_DOCS else None,
    redoc_url="/redoc" if settings.ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if settings.ENABLE_API_DOCS else None,
)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # Report which fields were wrong, never the values: they are patient data.
    problems = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    logger.error(f"Validation error on {request.url.path}: {[(p['loc'], p['type']) for p in problems]}")
    return JSONResponse(status_code=422, content={"detail": problems})

# Audit Middleware
@app.middleware("http")
async def audit_logging_middleware(request: Request, call_next):
    start_time = time.time()
    
    # Log Request (Headers & Method) - Body is consumed so be careful logging it here without buffering
    logger.info(f"Incoming Request: {request.method} {request.url.path}")
    
    response = await call_next(request)
    
    process_time = time.time() - start_time
    logger.info(f"Request completed in {process_time:.4f}s with status {response.status_code}")
    
    return response

# CORS Middleware
# Origins are configurable via the ALLOWED_ORIGINS env var (comma-separated).
# When wildcarded, credentials must be disabled per the CORS spec.
allowed_origins = [o.strip() for o in settings.ALLOWED_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials="*" not in allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
# Note: We do not use a trailing slash in the prefix to avoid 307 redirects.
# Dialogflow routes are guarded by OIDC ID-token verification; Twilio routes
# authenticate via X-Twilio-Signature inside the handler (it cannot send OIDC).
app.include_router(
    webhook.router, prefix="/api/webhook", tags=["Webhook"],
    dependencies=[Depends(verify_dialogflow_oidc)],
)
app.include_router(
    tools.router, prefix="/api/tools", tags=["Tools"],
    dependencies=[Depends(verify_dialogflow_oidc)],
)
app.include_router(twilio.router, prefix="/api/twilio", tags=["Twilio"])

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "clinic-agent-backend"}
