---
file: gcp-clinic-agent/app/api/webhook.py
endpoint: /api/webhook
method: POST
authentication: Google OIDC ID token (Dialogflow service agent)
related_docs:
  - ../services/APPOINTMENT_SERVICE.md
  - ../services/PATIENT_SERVICE.md
  - TOOLS_API.md
---

# Webhook API

Dialogflow CX fulfillment webhook endpoint. Routes requests to appropriate services based on fulfillment tags.

## Endpoint

```
POST /api/webhook
```

## Authentication

Called by Dialogflow CX with its webhook auth set to **Service agent token →
ID token**. Each request carries a Google-signed OIDC ID token:
```
Authorization: Bearer <google-oidc-id-token>
```
The backend verifies the token (signature, audience, and the Dialogflow
service-agent identity) in `app/core/security.py`. Invalid or missing tokens are
rejected with `401`/`403`.

## Request Format

Dialogflow CX sends webhook requests in this format:

```json
{
  "detectIntentResponseId": "abc123",
  "intentInfo": {
    "lastMatchedIntent": "projects/.../intents/...",
    "displayName": "book_appointment",
    "confidence": 0.95
  },
  "pageInfo": {
    "currentPage": "projects/.../pages/...",
    "displayName": "Booking Page"
  },
  "sessionInfo": {
    "session": "projects/.../sessions/abc123",
    "parameters": {
      "phone_number": "+14165550123",
      "patient_id": "uuid-here",
      "appointment_time": "2026-01-30T10:00:00"
    }
  },
  "fulfillmentInfo": {
    "tag": "book_appointment"
  },
  "text": "Yes, book it",
  "languageCode": "en"
}
```

## Fulfillment Tags

The webhook routes requests based on `fulfillmentInfo.tag`:

| Tag | Service | Function | Description |
|-----|---------|----------|-------------|
| `book_appointment` | appointment_service | `book_appointment()` | Create new appointment |
| `search_appointment` | appointment_service | `search_appointment()` | Find patient's appointments |
| `cancel_appointment` | appointment_service | `cancel_appointment()` | Cancel an appointment |
| `create_client` | patient_service | `create_patient()` | Register new patient |
| `search_client` | patient_service | `search_client()` | Look up patient by phone |

## Routing Logic

```python
@router.post("/")
async def webhook(request: Request):
    payload = await request.json()

    tag = payload.get("fulfillmentInfo", {}).get("tag")
    logger.info(f"Webhook called with tag: {tag}")

    # Route based on tag
    if tag == "book_appointment":
        return await appointment_service.book_appointment(payload)

    elif tag == "search_appointment":
        return await appointment_service.search_appointment(payload)

    elif tag == "cancel_appointment":
        return await appointment_service.cancel_appointment(payload)

    elif tag == "create_client":
        return await patient_service.create_patient(payload)

    elif tag == "search_client":
        return await patient_service.search_client(payload)

    else:
        # Unknown tag
        return {
            "fulfillmentResponse": {
                "messages": [{
                    "text": {
                        "text": ["I'm not sure how to help with that."]
                    }
                }]
            }
        }
```

## Response Format

All webhook responses follow the Dialogflow CX format:

```json
{
  "fulfillmentResponse": {
    "messages": [
      {
        "text": {
          "text": ["Response message for the user"]
        }
      }
    ]
  },
  "sessionInfo": {
    "parameters": {
      "key": "value"
    }
  },
  "targetPage": "projects/.../pages/...",
  "targetFlow": "projects/.../flows/..."
}
```

### Response Fields

| Field | Required | Description |
|-------|----------|-------------|
| `fulfillmentResponse.messages` | Yes | Messages to speak/display |
| `sessionInfo.parameters` | No | Update session state |
| `targetPage` | No | Navigate to specific page |
| `targetFlow` | No | Navigate to specific flow |

## Session Parameters

### Input Parameters (from Dialogflow)

Parameters available in `sessionInfo.parameters`:

| Parameter | Source | Description |
|-----------|--------|-------------|
| `phone_number` | User input | Caller's phone number |
| `patient_id` | Previous webhook | Patient UUID |
| `first_name` | User input | Patient's first name |
| `last_name` | User input | Patient's last name |
| `appointment_time` | User selection | Selected datetime |
| `doctor_id` | User selection | Selected doctor UUID |
| `visit_reason` | User input | Reason for visit |
| `is_emergency` | User input | Emergency flag |
| `user_phone` | Twilio | Caller's phone from Twilio |
| `current_time` | System | Current timestamp |

### Output Parameters (set by webhook)

Parameters set by webhook for subsequent turns:

| Parameter | Set By | Description |
|-----------|--------|-------------|
| `patient_id` | search_client, create_patient | For booking |
| `first_name` | search_client, create_patient | For personalization |
| `status` | search_client | "existing_patient" or "new_patient" |
| `last_doctor_id` | search_client | Previous doctor UUID |
| `last_doctor_name` | search_client | Previous doctor name |
| `available_dates` | find_available_dates | List of dates |
| `daily_slots` | get_slots_for_day | List of slots |
| `appointment_id` | search_appointment, book | For cancellation |

## Pydantic Schema

Request and response models are defined in `app/schemas/dialogflow.py`:

```python
class IntentInfo(BaseModel):
    lastMatchedIntent: str
    displayName: str
    confidence: Optional[float] = None

class PageInfo(BaseModel):
    currentPage: str
    displayName: Optional[str] = None

class SessionInfo(BaseModel):
    session: str
    parameters: Dict[str, Any] = {}

class FulfillmentInfo(BaseModel):
    tag: str

class WebhookRequest(BaseModel):
    detectIntentResponseId: Optional[str] = None
    intentInfo: Optional[IntentInfo] = None
    pageInfo: Optional[PageInfo] = None
    sessionInfo: SessionInfo
    fulfillmentInfo: FulfillmentInfo
    text: Optional[str] = None
    languageCode: Optional[str] = None

class WebhookResponse(BaseModel):
    fulfillmentResponse: Dict[str, Any]
    sessionInfo: Optional[Dict[str, Any]] = None
    targetPage: Optional[str] = None
    targetFlow: Optional[str] = None
```

## Error Handling

Errors are caught and returned as user-friendly messages:

```python
try:
    return await service.function(payload)
except Exception as e:
    logger.error(f"Webhook error: {str(e)}")
    return {
        "fulfillmentResponse": {
            "messages": [{
                "text": {
                    "text": ["I'm having trouble right now. Please try again."]
                }
            }]
        }
    }
```

## Dialogflow CX Configuration

### Webhook Setup

In Dialogflow CX console:
1. Go to **Manage** > **Webhooks**
2. Create webhook with URL: `https://YOUR-SERVICE.run.app/api/webhook`
3. Set **Authentication** to **Service agent token → ID token** (Google OIDC).
   No shared header secret is used.

### Fulfillment Configuration

In page/flow fulfillment:
1. Enable **Call webhook**
2. Select the webhook
3. Set **Tag** (e.g., `book_appointment`)

### Example Flow Configuration

```yaml
# Booking page fulfillment
page: Booking Page
entry_fulfillment:
  webhook: clinic-webhook
  tag: book_appointment
  return_partial_responses: false
```

## Logging

All webhook calls are logged for debugging:

```python
logger.info(f"Received webhook with tag: {tag}")
```

Logs include:
- Fulfillment tag
- Response time and status
- Errors, without patient data

Session parameters are not logged, because they contain names and phone numbers.

## Testing Webhooks

### Local Testing

Run the server locally with `AUTH_ENFORCE=false` so OIDC is in
log-only mode and you can call it without a Google token:

```bash
curl -X POST http://localhost:8000/api/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "fulfillmentInfo": {"tag": "search_client"},
    "sessionInfo": {
      "session": "test-session",
      "parameters": {
        "phone_number": "+14165550123",
        "first_name": "John",
        "last_name": "Smith"
      }
    }
  }'
```

### Dialogflow CX Test Console

1. Go to **Test Agent** in Dialogflow CX
2. Start conversation
3. Watch webhook calls in **Diagnostic Info**
