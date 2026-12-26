---
file: gcp-clinic-agent/app/api/tools.py
base_url: /api/tools
authentication: Google OIDC ID token (Dialogflow service agent)
related_docs:
  - ../services/APPOINTMENT_SERVICE.md
  - ../services/PATIENT_SERVICE.md
  - ../data/SCHEMA.yaml
---

# Tools API

REST API endpoints for appointment and patient management. These endpoints are called by Dialogflow CX tools.

## Base URL

```
https://YOUR-SERVICE.run.app/api/tools
```

## Authentication

These endpoints are called by Dialogflow CX, whose tool auth is set to
**Service agent token → ID token**. Each request carries a Google-signed OIDC
ID token:
```
Authorization: Bearer <google-oidc-id-token>
```
The backend verifies the token's signature, audience, and that the caller is the
expected Dialogflow service-agent service account (`app/core/security.py`).
Unauthenticated requests are rejected with `401`/`403`. (`/health` is open.)

## Endpoints

### POST /find-available-dates

Scans multiple days to find dates with available appointment slots.

**Request Body**:
```json
{
  "start_date": "2026-01-28",
  "date_range": "7",
  "time_preference": "morning",
  "doctor_id": "uuid-optional"
}
```

**Parameters**:

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `start_date` | string/object | No | today | Start of search window |
| `date_range` | string/int | No | "7" | Number of days to scan |
| `time_preference` | string | No | "any" | "morning", "afternoon", or "any" |
| `doctor_id` | uuid | No | null | Filter to specific doctor |

**Response**:
```json
{
  "available_dates": [
    {
      "date": "2026-01-29",
      "weekday": "Thursday",
      "status": "All Day"
    },
    {
      "date": "2026-01-30",
      "weekday": "Friday",
      "status": "Morning Only"
    }
  ],
  "message": "I found the following available dates..."
}
```

**Status Values**:
- `"All Day"` - Both morning and afternoon available
- `"Morning Only"` - Only slots before 12 PM
- `"Afternoon Only"` - Only slots at/after 12 PM

---

### POST /get-slots-for-day

Returns specific time slots for a chosen date.

**Request Body**:
```json
{
  "date": "2026-01-30",
  "time_preference": "any",
  "doctor_id": "uuid-optional"
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `date` | string/object | Yes | Target date |
| `time_preference` | string | No | "morning", "afternoon", or "any" |
| `doctor_id` | uuid | No | Filter to specific doctor |

**Response**:
```json
{
  "daily_slots": [
    {
      "time": "09:00 AM",
      "doctor_name": "Dr. Williams",
      "doctor_id": "d4e5f6a7-b8c9-0123-def0-234567890123"
    },
    {
      "time": "10:00 AM",
      "doctor_name": "Dr. Chen",
      "doctor_id": "e5f6a7b8-c9d0-1234-ef01-345678901234"
    }
  ],
  "message": "2 slots found."
}
```

---

### POST /book-appointment

Creates a new appointment.

**Request Body**:
```json
{
  "patient_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "appointment_time": "2026-01-30T10:00:00",
  "doctor_id": "d4e5f6a7-b8c9-0123-def0-234567890123",
  "visit_reason": "Annual checkup",
  "is_emergency": false
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `patient_id` | uuid | Yes* | Patient identifier |
| `phone_number` | string | No | *Used to find the patient when `patient_id` is missing |
| `appointment_time` | string/object | Yes | Full date and time in clinic time; a time without a date is refused |
| `doctor_id` | uuid | No | Doctor from the chosen slot; must be free at that time (any free doctor if not provided) |
| `visit_reason` | string | No | Notes for the appointment |
| `is_emergency` | boolean | No | Emergency flag |

**Response**:
```json
{
  "confirmation_code": "12345678",
  "doctor_name": "Dr. Williams",
  "status": "confirmed",
  "message": "Great. I've booked your appointment with Dr. Williams on Friday, January 30 at 10:00 AM."
}
```

If nothing was booked, the answer is `422` with `"status": "failed"` and a `message`
that tells the agent what to do next.

---

### POST /search-appointment

Finds a patient's upcoming appointments.

**Request Body**:
```json
{
  "phone_number": "+14165550123",
  "first_name": "John",
  "last_name": "Smith"
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `phone_number` | string | Yes | Patient's phone number |
| `first_name` | string | Yes | Patient's first name; must match the profile |
| `last_name` | string | Yes | Patient's last name; must match the profile |

**Response (Found)**:
```json
{
  "fulfillmentResponse": {
    "messages": [
      {
        "text": {
          "text": ["I found your appointment on Thursday, January 30th at 10:00 AM with Dr. Williams."]
        }
      }
    ]
  },
  "sessionInfo": {
    "parameters": {
      "appointment_id": "11111111-1111-1111-1111-111111111111",
      "appointment_time": "2026-01-30T10:00:00",
      "doctor_name": "Dr. Williams"
    }
  }
}
```

**Response (Not Found)**:
```json
{
  "fulfillmentResponse": {
    "messages": [
      {
        "text": {
          "text": ["I couldn't find any upcoming appointments for this phone number."]
        }
      }
    ]
  }
}
```

---

### POST /cancel-appointment

Cancels a scheduled appointment, only if it belongs to the verified patient.

**Request Body**:
```json
{
  "appointment_id": "11111111-1111-1111-1111-111111111111",
  "phone_number": "+14165550123",
  "first_name": "John",
  "last_name": "Smith"
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `appointment_id` | uuid | Yes | Appointment to cancel (from search) |
| `phone_number` | string | Yes | Patient's phone number |
| `first_name` | string | Yes | Patient's first name; must match the profile |
| `last_name` | string | Yes | Patient's last name; must match the profile |

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [
      {
        "text": {
          "text": ["Your appointment has been cancelled."]
        }
      }
    ]
  },
  "sessionInfo": {
    "parameters": {
      "appointment_id": null,
      "appointment_time": null
    }
  }
}
```

---

### POST /create-patient

Registers a new patient.

**Request Body**:
```json
{
  "first_name": "Jane",
  "last_name": "Doe",
  "phone_number": "416-555-0456"
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `first_name` | string | Yes | Patient's first name |
| `last_name` | string | Yes | Patient's last name |
| `phone_number` | string | Yes | Phone number (any format) |

**Response**:
```json
{
  "patient_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
  "first_name": "Jane",
  "last_name": "Doe",
  "last_doctor_name": null,
  "last_doctor_id": null,
  "message": "I've created your profile, Jane."
}
```

---

### POST /search-patient

Finds a patient by phone number and full name. A wrong name and an unknown number
get the same answer, so the response never reveals who is a patient.

**Request Body**:
```json
{
  "phone_number": "+14165550123",
  "first_name": "John",
  "last_name": "Smith"
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `phone_number` | string | Yes | Phone number to search |
| `first_name` | string | Yes | Patient's first name; must match the profile |
| `last_name` | string | Yes | Patient's last name; must match the profile |

**Response (Found)**:
```json
{
  "patient_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "first_name": "John",
  "last_name": "Smith",
  "last_doctor_name": "Dr. Williams",
  "last_doctor_id": "d4e5f6a7-b8c9-0123-def0-234567890123",
  "message": "Welcome back, John."
}
```

**Response (Not Found)**:
```json
{
  "patient_id": null,
  "first_name": null,
  "last_name": null,
  "last_doctor_name": null,
  "last_doctor_id": null,
  "message": "I couldn't find a profile matching that name and phone number."
}
```

---

### POST /search-doctor

Searches for a doctor by name.

**Request Body**:
```json
{
  "doctor_name": "Williams"
}
```

**Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `doctor_name` | string | Yes | Doctor's last name |

**Response (Found)**:
```json
{
  "doctor_id": "d4e5f6a7-b8c9-0123-def0-234567890123",
  "doctor_name": "Dr. Sarah Williams",
  "message": "I found Dr. Williams."
}
```

---

## Request Models (Pydantic)

Every tool takes flat JSON fields, as shown above. The models in `app/api/tools.py`
extend `ToolRequest`, which undoes the extra nesting the LLM sometimes adds, such as
`{"first_name": {"first_name": "Marie"}}`. The services use Dialogflow's
`sessionInfo.parameters` format internally, and `search-appointment` and
`cancel-appointment` return that format.

## Error Handling

All endpoints return consistent error responses:

**Validation Error (422)**:
```json
{
  "detail": [
    {
      "loc": ["body", "phone_number"],
      "msg": "Field required",
      "type": "missing"
    }
  ]
}
```

**Business Logic Error**: the same fields as a normal answer, with the reason in `message`.

## Adding New Tools

To add a new tool endpoint:

1. **Add Pydantic Model** (if needed):
```python
class NewToolRequest(ToolRequest):
    doctor_name: str = Field(..., description="The doctor's last name.")
```

2. **Add Route**:
```python
@router.post("/new-tool")
async def new_tool(request: NewToolRequest):
    payload = {"sessionInfo": {"parameters": request.model_dump()}}
    return await some_service.new_function(payload)
```

3. **Register in Dialogflow**:
   - Update OpenAPI spec in `scripts/create_dialogflow_tools.py`
   - Run script to update Dialogflow CX

## Dialogflow CX Tool Registration

Tools are registered with Dialogflow CX via OpenAPI spec:

```python
# In scripts/create_dialogflow_tools.py
openapi_spec = {
    "openapi": "3.1.0",
    "info": {"title": "Clinic Tools", "version": "1.0.0"},
    "servers": [{"url": "https://clinic-agent-...run.app"}],
    "paths": {
        "/api/tools/find-available-dates": {
            "post": {
                "operationId": "findAvailableDates",
                "summary": "Find available appointment dates",
                ...
            }
        },
        ...
    }
}
```
