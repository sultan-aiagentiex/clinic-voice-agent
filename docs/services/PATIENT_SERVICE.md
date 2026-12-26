---
file: gcp-clinic-agent/app/services/patient_service.py
dependencies:
  - app.db.supabase_client
  - app.services.utils
related_docs:
  - ../business_rules/PHONE_NORMALIZATION.md
  - ../data/SCHEMA.yaml
---

# Patient Service

Business logic for patient management including lookup, registration, and profile management.

## Functions

### `create_patient(payload: Dict) -> Dict`

Registers a new patient in the system.

**Input Parameters** (from `sessionInfo.parameters`):

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `first_name` | str | Yes | Patient's first name |
| `last_name` | str | Yes | Patient's last name |
| `phone_number` | str | Yes | Patient's phone number (any format) |

**Process Flow**:

1. **Extract Parameters**
   ```python
   session_params = payload.get("sessionInfo", {}).get("parameters", {})
   first_name = session_params.get("first_name")
   last_name = session_params.get("last_name")
   phone_raw = session_params.get("phone_number")
   ```

2. **Normalize Phone Number** (See [PHONE_NORMALIZATION.md](../business_rules/PHONE_NORMALIZATION.md))
   ```python
   from app.services.utils import normalize_phone_canada
   phone = normalize_phone_canada(phone_raw)  # Returns "+1XXXXXXXXXX"
   ```

3. **Check for Existing Patient**
   ```python
   # Phone AND full name must match. Another person on the same phone
   # gets a new profile instead of someone else's.
   existing = find_verified_patients(supabase, phone, first_name, last_name)
   ```

4. **Create New Patient**
   ```python
   data = {
       "first_name": first_name,
       "last_name": last_name,
       "phone": phone
   }
   result = supabase.table("patients").insert(data).execute()
   patient_id = result.data[0]["id"]
   ```

5. **Set Session Parameters**
   ```python
   return {
       "sessionInfo": {
           "parameters": {
               "patient_id": patient_id,
               "first_name": first_name,
               "status": "new_patient"
           }
       }
   }
   ```

**Response (New Patient)**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["Great, I've created your profile."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "patient_id": "uuid-new-patient",
      "first_name": "Jane",
      "last_name": "Doe",
      "status": "new_patient"
    }
  }
}
```

**Response (Existing Patient)**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["I found an existing profile for you."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "patient_id": "uuid-existing",
      "first_name": "Jane",
      "last_name": "Doe",
      "status": "existing_patient"
    }
  }
}
```

**Error Responses**:
- Missing first name: `"I need your first name to create a profile."`
- Missing last name: `"I need your last name to create a profile."`
- Missing phone: `"I need a phone number to create a profile."`
- Invalid phone: `"I couldn't understand that phone number. Please try again."`

---

### `search_client(payload: Dict) -> Dict`

Looks up an existing patient by phone number **and full name**, using
`find_verified_patients`. Names are compared without case, accents or punctuation.
If either part is wrong the answer is the same as for an unknown number.

**Input Parameters** (from `sessionInfo.parameters`):

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `phone_number` | str | Yes | Phone number to search |
| `first_name` | str | Yes | Must match the profile |
| `last_name` | str | Yes | Must match the profile |

**Process Flow**:

1. **Extract and Normalize Phone**
   ```python
   phone_raw = session_params.get("phone_number")
   phone = normalize_phone_canada(phone_raw)
   ```

2. **Search Patient**
   ```python
   # Searches the E.164 and 10-digit formats, then keeps only full-name matches
   matches = find_verified_patients(supabase, phone, first_name, last_name)
   ```

3. **If Found: Get Last Doctor Info**
   ```python
   patient = matches[0]
   patient_id = patient["id"]

   # Query last appointment to get preferred doctor
   last_appt = supabase.table("appointments")\
       .select("doctor_id, doctors(first_name, last_name)")\
       .eq("patient_id", patient_id)\
       .eq("status", "completed")\
       .order("appointment_datetime", desc=True)\
       .limit(1)\
       .execute()

   if last_appt.data:
       last_doctor_id = last_appt.data[0]["doctor_id"]
       last_doctor_name = f"Dr. {last_appt.data[0]['doctors']['last_name']}"
   ```

4. **Return Response with Session Parameters**

**Response (Found)**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["Welcome back, John."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "patient_id": "uuid-here",
      "first_name": "John",
      "last_name": "Smith",
      "last_doctor_id": "uuid-doctor",
      "last_doctor_name": "Dr. Williams",
      "status": "existing_patient"
    }
  }
}
```

**Response (Not Found)**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["I couldn't find a profile with that phone number. Let me help you register."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "status": "new_patient"
    }
  }
}
```

---

## Parameter Extraction

The service uses `get_param()` from `utils.py` to extract parameters with fallback:

```python
from app.services.utils import get_param

# Checks: Session > Page > Intent parameters
phone = get_param(payload, "phone_number")
```

Priority order:
1. `sessionInfo.parameters`
2. `pageInfo.formInfo.parameterInfo`
3. `intentInfo.parameters`

---

## Phone Number Handling

**Critical**: Phone numbers come in many formats from users and Dialogflow:

| Input Format | After Normalization |
|--------------|---------------------|
| `"4165550123"` | `"+14165550123"` |
| `"(416) 555-0123"` | `"+14165550123"` |
| `"416-555-0123"` | `"+14165550123"` |
| `"1-416-555-0123"` | `"+14165550123"` |
| `"+14165550123"` | `"+14165550123"` |
| `{"original": "416-555-0123", ...}` | `"+14165550123"` |

See [PHONE_NORMALIZATION.md](../business_rules/PHONE_NORMALIZATION.md) for full details.

---

## Session Parameters Set

| Parameter | Set By | Description |
|-----------|--------|-------------|
| `patient_id` | Both functions | UUID for subsequent operations |
| `first_name` | Both functions | For personalization |
| `last_name` | Both functions | For confirmation |
| `status` | Both functions | `"new_patient"` or `"existing_patient"` |
| `last_doctor_id` | search_client | For "book with same doctor" feature |
| `last_doctor_name` | search_client | For voice prompt |

---

## Database Queries Used

| Operation | Table | Query |
|-----------|-------|-------|
| Check existing patient | patients | `SELECT * FROM patients WHERE phone = :phone` |
| Create patient | patients | `INSERT INTO patients (first_name, last_name, phone)` |
| Get last appointment | appointments | `SELECT doctor_id FROM appointments WHERE patient_id = :id AND status = 'completed' ORDER BY datetime DESC LIMIT 1` |

---

## Error Handling

```python
try:
    # Business logic
except Exception as e:
    logger.error(f"Error in search_client: {str(e)}")
    return {
        "fulfillmentResponse": {
            "messages": [{"text": {"text": ["I'm having trouble looking up your profile. Please try again."]}}]
        }
    }
```

---

## Key Implementation Notes

1. **Duplicate Prevention**: `create_patient` checks for existing patient before creating. Returns existing patient if found.

2. **Phone Search Fallback**: Searches both E.164 format (`+1XXXXXXXXXX`) and 10-digit format to handle DB inconsistencies.

3. **Last Doctor Feature**: Retrieves last completed appointment to enable "book with same doctor" flow.

4. **Status Flag**: Sets `status` parameter to route conversation flow (new vs existing patient).
