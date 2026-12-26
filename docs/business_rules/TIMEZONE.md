---
related_files:
  - ../../gcp-clinic-agent/app/services/appointment_service.py
  - ../../gcp-clinic-agent/app/services/utils.py
constants:
  CLINIC_TIMEZONE: America/Toronto
  DATABASE_TIMEZONE: UTC
---

# Timezone Handling

This document describes how the system handles timezone conversions between user input, database storage, and display.

## Core Principle

```
User Input (Toronto) → Convert to UTC → Store in Database
Database (UTC) → Convert to Toronto → Display to User
```

## Timezone Configuration

```python
import pytz

CLINIC_TIMEZONE = pytz.timezone('America/Toronto')
# America/Toronto observes:
# - EST (Eastern Standard Time): UTC-5 in winter
# - EDT (Eastern Daylight Time): UTC-4 in summer
```

## User Input → Database (Storage)

When a user says "10:00 AM on January 30th", this is **wall clock time in Toronto**.

### The Problem

Dialogflow may return datetime with incorrect or no timezone:
- `"2026-01-30T10:00:00"` (no timezone)
- `"2026-01-30T10:00:00-05:00"` (correct EST)
- `"2026-01-30T10:00:00Z"` (wrong - treats Toronto time as UTC)

### The Solution: Wall Clock Strategy

```python
from dateutil.parser import parse
import pytz

CLINIC_TIMEZONE = pytz.timezone('America/Toronto')

def store_appointment_time(dt_input):
    # Step 1: Parse the datetime
    if isinstance(dt_input, str):
        dt = parse(dt_input)
    elif isinstance(dt_input, dict):
        # Dialogflow dict format: {year, month, day, hours, minutes}
        dt = datetime(
            year=dt_input['year'],
            month=dt_input['month'],
            day=dt_input['day'],
            hour=dt_input.get('hours', 0),
            minute=dt_input.get('minutes', 0)
        )

    # Step 2: Strip any timezone (treat as naive)
    dt_naive = dt.replace(tzinfo=None)

    # Step 3: Localize to Toronto (this IS the user's intended time)
    dt_local = CLINIC_TIMEZONE.localize(dt_naive)

    # Step 4: Convert to UTC for storage
    dt_utc = dt_local.astimezone(pytz.utc)

    return dt_utc.isoformat()  # "2026-01-30T15:00:00+00:00"
```

### Example Conversions (Winter - EST)

| User Says | Parsed | After Strip TZ | Localized Toronto | Stored UTC |
|-----------|--------|----------------|-------------------|------------|
| "10:00 AM Jan 30" | 10:00 (naive) | 10:00 | 10:00 EST | 15:00 UTC |
| "2:30 PM Jan 30" | 14:30 (naive) | 14:30 | 14:30 EST | 19:30 UTC |

### Example Conversions (Summer - EDT)

| User Says | Parsed | After Strip TZ | Localized Toronto | Stored UTC |
|-----------|--------|----------------|-------------------|------------|
| "10:00 AM Jun 15" | 10:00 (naive) | 10:00 | 10:00 EDT | 14:00 UTC |
| "2:30 PM Jun 15" | 14:30 (naive) | 14:30 | 14:30 EDT | 18:30 UTC |

## Database → User (Display)

When retrieving appointments, convert UTC back to Toronto time:

```python
def format_appointment_for_display(appointment):
    # Step 1: Parse UTC timestamp from database
    dt_utc = parse(appointment['appointment_datetime'])

    # Step 2: Ensure it has UTC timezone
    if dt_utc.tzinfo is None:
        dt_utc = pytz.utc.localize(dt_utc)

    # Step 3: Convert to Toronto
    dt_local = dt_utc.astimezone(CLINIC_TIMEZONE)

    # Step 4: Format for voice/display
    return dt_local.strftime("%A, %B %d at %I:%M %p")
    # "Thursday, January 30 at 10:00 AM"
```

### Display Format Examples

| Stored UTC | Toronto Time | Voice Output |
|------------|--------------|--------------|
| 2026-01-30T15:00:00Z | 10:00 AM EST | "Thursday, January 30th at 10:00 AM" |
| 2026-01-30T19:30:00Z | 2:30 PM EST | "Thursday, January 30th at 2:30 PM" |
| 2026-06-15T14:00:00Z | 10:00 AM EDT | "Monday, June 15th at 10:00 AM" |

## DST Transition Handling

Daylight Saving Time transitions can cause issues. The system handles them by:

1. **Never storing DST offset** - Always store UTC
2. **Trusting wall clock time** - If user says "10 AM", that's 10 AM regardless of DST
3. **Using pytz.localize()** - Correctly handles DST for the given date

### DST Transition Dates (2026 Toronto)

| Transition | Date | Change |
|------------|------|--------|
| Spring Forward | March 8, 2026 2:00 AM | EST → EDT (lose 1 hour) |
| Fall Back | November 1, 2026 2:00 AM | EDT → EST (gain 1 hour) |

### Edge Case: Appointment During "Lost" Hour

If a user tries to book 2:30 AM on March 8, 2026:
- This time doesn't exist (clocks jump from 2:00 to 3:00)
- `pytz.localize()` will handle this by choosing a valid time

```python
# This would raise AmbiguousTimeError or NonExistentTimeError
# pytz handles by default by choosing the earlier/later time
dt = CLINIC_TIMEZONE.localize(datetime(2026, 3, 8, 2, 30))
```

## Dialogflow DateTime Formats

Dialogflow CX can return datetime in multiple formats:

### Format 1: ISO String
```json
{
  "appointment_time": "2026-01-30T10:00:00-05:00"
}
```

### Format 2: Dict Object
```json
{
  "appointment_time": {
    "year": 2026,
    "month": 1,
    "day": 30,
    "hours": 10,
    "minutes": 0
  }
}
```

### Format 3: Nested Object
```json
{
  "appointment_time": {
    "date": {
      "year": 2026,
      "month": 1,
      "day": 30
    },
    "time": {
      "hours": 10,
      "minutes": 0
    }
  }
}
```

### Parsing All Formats

```python
def parse_dialogflow_datetime(dt_value):
    if isinstance(dt_value, str):
        return parse(dt_value)

    if isinstance(dt_value, dict):
        # Check for nested format
        if 'date' in dt_value:
            date_part = dt_value['date']
            time_part = dt_value.get('time', {})
            return datetime(
                year=date_part['year'],
                month=date_part['month'],
                day=date_part['day'],
                hour=time_part.get('hours', 0),
                minute=time_part.get('minutes', 0)
            )

        # Simple dict format
        return datetime(
            year=dt_value['year'],
            month=dt_value['month'],
            day=dt_value['day'],
            hour=dt_value.get('hours', 0),
            minute=dt_value.get('minutes', 0)
        )

    raise ValueError(f"Cannot parse datetime: {dt_value}")
```

## Querying Appointments by Date

When querying appointments for a specific day, convert the day boundaries to UTC:

```python
def get_appointments_for_day(target_date, doctor_id):
    # target_date is a date object (no time)

    # Day boundaries in Toronto
    day_start_local = CLINIC_TIMEZONE.localize(
        datetime.combine(target_date, time.min)  # 00:00:00
    )
    day_end_local = CLINIC_TIMEZONE.localize(
        datetime.combine(target_date, time.max)  # 23:59:59.999999
    )

    # Convert to UTC for query
    day_start_utc = day_start_local.astimezone(pytz.utc)
    day_end_utc = day_end_local.astimezone(pytz.utc)

    # Query
    return supabase.table("appointments")\
        .select("*")\
        .eq("doctor_id", doctor_id)\
        .gte("appointment_datetime", day_start_utc.isoformat())\
        .lt("appointment_datetime", day_end_utc.isoformat())\
        .execute()
```

### Example: January 30, 2026 (EST)

```
Toronto day: Jan 30, 00:00 - Jan 30, 23:59
UTC range:   Jan 30, 05:00 - Jan 31, 04:59

Query: WHERE datetime >= '2026-01-30T05:00:00Z'
         AND datetime < '2026-01-31T05:00:00Z'
```

## Session Parameters

The system passes timezone context to Dialogflow:

```python
session_params = {
    "current_time": datetime.now(CLINIC_TIMEZONE).isoformat(),
    "human_date": datetime.now(CLINIC_TIMEZONE).strftime("%A, %B %d, %Y"),
    "clinic_time_zone": "America/Toronto"
}
```

This helps the playbook:
- Know current date/time for "today", "tomorrow" references
- Format dates consistently
- Handle "next Monday" type requests

## Common Mistakes to Avoid

### Mistake 1: Using UTC for User Display
```python
# WRONG
dt_utc = parse(appointment['appointment_datetime'])
return dt_utc.strftime("%I:%M %p")  # Shows UTC time!

# CORRECT
dt_utc = parse(appointment['appointment_datetime'])
dt_local = dt_utc.astimezone(CLINIC_TIMEZONE)
return dt_local.strftime("%I:%M %p")  # Shows Toronto time
```

### Mistake 2: Not Stripping Timezone on Input
```python
# WRONG - may double-convert if input has wrong TZ
dt = parse(user_input)
dt_utc = dt.astimezone(pytz.utc)

# CORRECT - strip and re-localize
dt = parse(user_input)
dt_naive = dt.replace(tzinfo=None)
dt_local = CLINIC_TIMEZONE.localize(dt_naive)
dt_utc = dt_local.astimezone(pytz.utc)
```

### Mistake 3: Using datetime.now() Without Timezone
```python
# WRONG - uses system timezone
now = datetime.now()

# CORRECT - explicit timezone
now = datetime.now(CLINIC_TIMEZONE)
# or
now = datetime.now(pytz.utc)
```

## Quick Reference

| Operation | Code |
|-----------|------|
| Current time (Toronto) | `datetime.now(CLINIC_TIMEZONE)` |
| Current time (UTC) | `datetime.now(pytz.utc)` |
| User input → UTC | `CLINIC_TIMEZONE.localize(dt_naive).astimezone(pytz.utc)` |
| UTC → Toronto | `dt_utc.astimezone(CLINIC_TIMEZONE)` |
| Format for voice | `dt_local.strftime("%A, %B %d at %I:%M %p")` |
