---
file: gcp-clinic-agent/app/services/appointment_service.py
dependencies:
  - app.db.supabase_client
  - app.services.utils
  - pytz
  - dateutil.parser
constants:
  CLINIC_TIMEZONE: America/Toronto
  SLOT_DURATION_MINUTES: 30
  MAX_LOOKAHEAD_WEEKS: 8
related_docs:
  - ../business_rules/AVAILABILITY.md
  - ../business_rules/TIMEZONE.md
  - ../data/SCHEMA.yaml
---

# Appointment Service

Core business logic for appointment management including booking, searching, cancelling, and availability checking.

## Constants

```python
CLINIC_TIMEZONE = pytz.timezone('America/Toronto')
SLOT_DURATION_MINUTES = 30
MAX_LOOKAHEAD_WEEKS = 8
```

## Functions

### `book_appointment(payload: Dict) -> Dict`

Creates a new appointment record.

**Input Parameters** (from `sessionInfo.parameters`):

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `selected_time` or `appointment_time` | str/dict | Yes | Appointment datetime |
| `patient_id` | uuid | Yes* | Patient identifier |
| `phone_number` | str | Yes* | Alternative to patient_id |
| `doctor_id` | uuid | No | Doctor to book with (any free doctor if not provided) |
| `visit_reason` | str | No | Notes for the appointment |
| `is_emergency` | bool | No | Emergency flag |
| `prefer_last_doctor` | bool | No | Use patient's last doctor |
| `last_doctor_id` | uuid | No | ID of patient's previous doctor |

**Process Flow**:

1. **Extract Parameters**
   ```python
   session_params = payload.get("sessionInfo", {}).get("parameters", {})
   appointment_time = session_params.get("selected_time") or session_params.get("appointment_time")
   ```

2. **Parse DateTime** (See [TIMEZONE.md](../business_rules/TIMEZONE.md))
   ```python
   dt = parse_dialogflow_datetime(appointment_time)
   dt_naive = dt.replace(tzinfo=None)  # Strip timezone
   dt_local = CLINIC_TIMEZONE.localize(dt_naive)  # Treat as Toronto
   dt_utc = dt_local.astimezone(pytz.utc)  # Convert to UTC
   ```

3. **Validate Patient**
   - Requires either `patient_id` or lookup by `phone_number`
   - Returns error if patient cannot be identified

4. **Select Doctor**
   - If `prefer_last_doctor=true` and `last_doctor_id` exists, use it
   - If `doctor_id` provided, it must be an active doctor; an unknown ID is refused
   - Otherwise, any doctor who is free at that time
   - The time must be a free slot for that doctor (`find_free_slots`, the same rule
     `get_slots_for_day` uses), otherwise the booking is refused

5. **Classify Appointment Type**
   ```python
   if is_emergency:
       appointment_type = "emergency"
   elif "follow" in visit_reason.lower():
       appointment_type = "follow_up"
   else:
       appointment_type = "regular"
   ```

6. **Insert Appointment**
   ```python
   data = {
       "patient_id": patient_id,
       "doctor_id": doctor_id,
       "appointment_datetime": dt_utc.isoformat(),
       "duration_minutes": 30,
       "status": "scheduled",
       "appointment_type": appointment_type,
       "notes": visit_reason
   }
   supabase.table("appointments").insert(data).execute()
   ```

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["Great. I've booked your appointment for Thursday, January 30th at 10:00 AM with Dr. Williams."]}}]
  }
}
```

**Error Responses**:
- Missing appointment time: `"I need an appointment time to book."`
- Missing patient ID: `"I can't book an appointment without your profile."`
- Someone else booked the same time first (database error `23P01`): same reply as a taken time
- Unknown doctor: `"That doctor ID doesn't exist. ..."`
- Time taken or outside working hours: `"That time is not available. ..."`

---

### `search_appointment(payload: Dict) -> Dict`

Finds a patient's upcoming scheduled appointments.

**Input Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `phone_number` | str | Yes | Patient's phone number |
| `first_name` | str | Yes | Must match the profile |
| `last_name` | str | Yes | Must match the profile |

**Process Flow**:

1. Normalize phone number
2. Verify the patient by phone and full name (`find_verified_patients`)
3. Query appointments table for:
   - `status = 'scheduled'`
   - `appointment_datetime >= now()`
4. Order by `appointment_datetime ASC`
5. Return first appointment found

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["I found your appointment on Thursday, January 30th at 10:00 AM."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "appointment_id": "uuid-here",
      "appointment_datetime": "2026-01-30T15:00:00Z"
    }
  }
}
```

---

### `cancel_appointment(payload: Dict) -> Dict`

Cancels an existing appointment.

**Input Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `appointment_id` | uuid | Yes | From session (set by search_appointment) |
| `phone_number` | str | Yes | Patient's phone number |
| `first_name` | str | Yes | Must match the profile |
| `last_name` | str | Yes | Must match the profile |

**Process Flow**:

1. Get `appointment_id` from session parameters
2. Verify the patient by phone and full name
3. Update the status to `"cancelled"`, only if the appointment is scheduled and belongs to that patient
4. Clear `appointment_id` and `appointment_time` from session

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["Your appointment has been cancelled."]}}]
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

### `find_available_dates(payload: Dict) -> Dict`

Scans multiple days to find dates with available appointment slots.

**Input Parameters**:

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `start_date` or `date` | str/dict | No | now | Start of search window |
| `date_range` | str/int | No | 7 | Days to scan |
| `time_preference` | str | No | "any" | "morning", "afternoon", or "any" |
| `doctor_id` | uuid | No | null | Filter to specific doctor |

**Algorithm** (See [AVAILABILITY.md](../business_rules/AVAILABILITY.md)):

1. Parse start date and range
2. If searching specific date (user said "January 15"), scan ±7 days around it
3. For each day in window:
   - Convert Python weekday to DB convention: `(weekday + 1) % 7`
   - Get doctor schedules from `doctor_availability`
   - Filter out dates in `doctor_exceptions`
   - Generate 30-minute slots from `start_time` to `end_time`
   - Check each slot for conflicts with existing appointments
   - Track morning (hour < 12) vs afternoon availability
4. If no slots found, extend search up to 8 weeks ahead (safety net)
5. Return up to 5 dates with availability status

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["I found availability on the following dates..."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "available_dates": [
        {"date": "2026-01-30", "weekday": "Thursday", "status": "All Day"},
        {"date": "2026-01-31", "weekday": "Friday", "status": "Morning Only"},
        {"date": "2026-02-03", "weekday": "Monday", "status": "Afternoon Only"}
      ]
    }
  }
}
```

---

### `get_slots_for_day(payload: Dict) -> Dict`

Returns specific time slots for a chosen date.

**Input Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `date` or `target_date` | str/dict | Yes | Target date |
| `time_preference` | str | No | "morning", "afternoon", or "any" |
| `doctor_id` | uuid | No | Filter to specific doctor |

**Process Flow**:

1. Parse target date, normalize to clinic timezone
2. Fetch active doctors (or filter to specific doctor)
3. Fetch doctor availability for that day of week
4. Fetch exceptions for that date
5. Fetch existing appointments for that day (UTC range)
6. For each doctor with availability:
   - Generate 30-minute slots
   - Filter by time preference
   - Check conflicts
   - Collect available slots with time and doctor name
7. Sort slots by time

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["Here are the available times for Thursday..."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "daily_slots": [
        {"time": "09:00 AM", "doctor_name": "Dr. Williams", "doctor_id": "uuid"},
        {"time": "09:30 AM", "doctor_name": "Dr. Williams", "doctor_id": "uuid"},
        {"time": "10:00 AM", "doctor_name": "Dr. Chen", "doctor_id": "uuid"}
      ]
    }
  }
}
```

---

### `search_doctor(payload: Dict) -> Dict`

Searches for a doctor by name.

**Input Parameters**:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `doctor_name` | str | Yes | Doctor's last name (or full name) |

**Process Flow**:

1. Extract doctor name, strip "Dr." prefix if present
2. Query doctors table with case-insensitive match on `last_name`
3. Filter for `status = 'active'`
4. Return first match

**Response**:
```json
{
  "fulfillmentResponse": {
    "messages": [{"text": {"text": ["I found Dr. Williams."]}}]
  },
  "sessionInfo": {
    "parameters": {
      "doctor_id": "uuid-here",
      "doctor_name": "Dr. Sarah Williams"
    }
  }
}
```

---

## Helper Functions

### `parse_dialogflow_datetime(dt_value: Any) -> datetime`

Parses Dialogflow's various datetime formats.

**Handles**:
- ISO 8601 strings: `"2026-01-30T10:00:00-05:00"`
- Dict format: `{"year": 2026, "month": 1, "day": 30, "hours": 10, "minutes": 0}`
- Nested Dialogflow objects

**Returns**: Python datetime object

---

## Error Handling Pattern

```python
try:
    # Business logic
    ...
except Exception as e:
    logger.error(f"Error in function_name: {str(e)}")
    return {
        "fulfillmentResponse": {
            "messages": [{"text": {"text": ["I'm having trouble accessing the system right now. Please try again later."]}}]
        }
    }
```

---

## Database Queries Used

| Operation | Table | Filter |
|-----------|-------|--------|
| Get patient | patients | `phone = :phone` |
| Get active doctors | doctors | `status = 'active'` |
| Get doctor schedule | doctor_availability | `doctor_id = :id AND day_of_week = :day AND is_active = true` |
| Get exceptions | doctor_exceptions | `doctor_id = :id AND exception_date = :date` |
| Get appointments | appointments | `doctor_id = :id AND status = 'scheduled' AND datetime in range` |
| Insert appointment | appointments | - |
| Update appointment | appointments | `id = :id` |

---

## Key Implementation Notes

1. **Timezone is Critical**: All user-facing times are `America/Toronto`. Database stores UTC. Always convert properly.

2. **Day of Week Conversion**: Python uses Monday=0, DB uses Sunday=0. Formula: `(weekday + 1) % 7`

3. **Slot Duration Fixed**: Currently hardcoded at 30 minutes. Not configurable per doctor.

4. **Doctor Fallback**: If no doctor specified, system auto-assigns any active doctor without notifying user.

5. **Safety Net**: If no availability in requested window, automatically extends search up to 8 weeks.
