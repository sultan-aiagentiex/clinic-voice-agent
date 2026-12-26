---
related_files:
  - ../../gcp-clinic-agent/app/services/appointment_service.py
related_tables:
  - doctor_availability
  - doctor_exceptions
  - appointments
constants:
  SLOT_DURATION_MINUTES: 30
  MAX_LOOKAHEAD_WEEKS: 8
  DEFAULT_DATE_RANGE: 7
---

# Availability Logic

This document describes how the system determines available appointment slots.

## Overview

The availability system combines three data sources:
1. **Doctor Availability** - Weekly recurring schedules
2. **Doctor Exceptions** - Days off, vacations, modified hours
3. **Appointments** - Existing bookings (conflicts)

## Slot Generation Algorithm

### Step 1: Identify Doctor's Schedule

Query the `doctor_availability` table for the target day:

```python
# Convert Python weekday to DB convention
# Python: Monday=0, Sunday=6
# Database: Sunday=0, Saturday=6
db_day = (current_day.weekday() + 1) % 7

schedules = supabase.table("doctor_availability")\
    .select("*")\
    .eq("doctor_id", doctor_id)\
    .eq("day_of_week", db_day)\
    .eq("is_active", True)\
    .execute()
```

**Day of Week Conversion Table**:

| Day | Python weekday() | DB day_of_week | Formula |
|-----|------------------|----------------|---------|
| Monday | 0 | 1 | (0+1)%7=1 |
| Tuesday | 1 | 2 | (1+1)%7=2 |
| Wednesday | 2 | 3 | (2+1)%7=3 |
| Thursday | 3 | 4 | (3+1)%7=4 |
| Friday | 4 | 5 | (4+1)%7=5 |
| Saturday | 5 | 6 | (5+1)%7=6 |
| Sunday | 6 | 0 | (6+1)%7=0 |

### Step 2: Check for Exceptions

Query `doctor_exceptions` for the specific date:

```python
exceptions = supabase.table("doctor_exceptions")\
    .select("*")\
    .eq("doctor_id", doctor_id)\
    .eq("exception_date", target_date.strftime("%Y-%m-%d"))\
    .execute()

if exceptions.data:
    # Doctor is unavailable on this date
    skip_this_doctor = True
```

### Step 3: Generate Time Slots

Create 30-minute slots from schedule start to end:

```python
SLOT_DURATION_MINUTES = 30
CLINIC_TIMEZONE = pytz.timezone('America/Toronto')

# Parse schedule times
start_time = datetime.strptime(schedule['start_time'], "%H:%M:%S").time()
end_time = datetime.strptime(schedule['end_time'], "%H:%M:%S").time()

# Create slot cursor
slot_cursor = CLINIC_TIMEZONE.localize(
    datetime.combine(target_date, start_time)
)
end_cursor = CLINIC_TIMEZONE.localize(
    datetime.combine(target_date, end_time)
)

# Generate slots
available_slots = []
while slot_cursor + timedelta(minutes=SLOT_DURATION_MINUTES) <= end_cursor:
    # Check if slot is in the future
    if slot_cursor > datetime.now(CLINIC_TIMEZONE):
        available_slots.append(slot_cursor)

    slot_cursor += timedelta(minutes=SLOT_DURATION_MINUTES)
```

**Example**: Doctor available 9:00 AM - 12:00 PM
```
09:00 AM → Slot 1
09:30 AM → Slot 2
10:00 AM → Slot 3
10:30 AM → Slot 4
11:00 AM → Slot 5
11:30 AM → Slot 6
12:00 PM → Not a slot (no room for 30-min appointment)
```

### Step 4: Filter by Time Preference

```python
time_preference = params.get("time_preference", "any")

for slot in available_slots:
    slot_hour = slot.hour

    if time_preference == "morning" and slot_hour >= 12:
        continue  # Skip afternoon slots

    if time_preference == "afternoon" and slot_hour < 12:
        continue  # Skip morning slots

    # Slot passes filter
    filtered_slots.append(slot)
```

**Time Preference Definitions**:
- `morning`: Hours < 12 (12:00 AM to 11:59 AM)
- `afternoon`: Hours >= 12 (12:00 PM to 11:59 PM)
- `any`: All hours

### Step 5: Check for Conflicts

Compare each slot against existing appointments:

```python
# Fetch appointments for the day
day_start_utc = slot_cursor.replace(hour=0, minute=0).astimezone(pytz.utc)
day_end_utc = slot_cursor.replace(hour=23, minute=59).astimezone(pytz.utc)

appointments = supabase.table("appointments")\
    .select("*")\
    .eq("doctor_id", doctor_id)\
    .eq("status", "scheduled")\
    .gte("appointment_datetime", day_start_utc.isoformat())\
    .lt("appointment_datetime", day_end_utc.isoformat())\
    .execute()

# Check each slot
for slot in available_slots:
    slot_start = slot
    slot_end = slot + timedelta(minutes=SLOT_DURATION_MINUTES)

    is_conflict = False
    for appt in appointments.data:
        appt_start = parse(appt['appointment_datetime']).astimezone(CLINIC_TIMEZONE)
        appt_end = appt_start + timedelta(minutes=appt['duration_minutes'])

        # Overlap formula: A overlaps B if A.start < B.end AND A.end > B.start
        if slot_start < appt_end and slot_end > appt_start:
            is_conflict = True
            break

    if not is_conflict:
        final_slots.append(slot)
```

**Conflict Detection Visual**:
```
Existing Appointment: 10:00 AM - 10:30 AM
                      |---------|

Slot 09:30:           |---| OK (ends before appt starts)
Slot 10:00:              |---| CONFLICT (exact overlap)
Slot 10:15:                |---| CONFLICT (partial overlap)
Slot 10:30:                   |---| OK (starts when appt ends)
```

## find_available_dates Algorithm

The `find_available_dates` function scans multiple days:

```python
async def find_available_dates(payload):
    # Parse parameters
    start_date = parse_date(params.get("start_date")) or datetime.now()
    date_range = int(params.get("date_range", 7))
    time_preference = params.get("time_preference", "any")
    doctor_id = params.get("doctor_id")  # Optional filter

    # Bulk fetch data for efficiency
    active_doctors = fetch_active_doctors()
    all_availability = fetch_all_availability()
    all_exceptions = fetch_exceptions_in_range(start_date, date_range)
    all_appointments = fetch_appointments_in_range(start_date, date_range)

    available_dates = []

    # Scan each day
    for day_offset in range(date_range):
        current_day = start_date + timedelta(days=day_offset)

        morning_available = False
        afternoon_available = False

        # Check each doctor
        for doctor in active_doctors:
            if doctor_id and doctor['id'] != doctor_id:
                continue

            # Get doctor's schedule for this day
            db_day = (current_day.weekday() + 1) % 7
            schedule = find_schedule(all_availability, doctor['id'], db_day)

            if not schedule:
                continue

            # Check for exceptions
            if has_exception(all_exceptions, doctor['id'], current_day):
                continue

            # Generate and check slots
            slots = generate_slots(schedule, current_day)
            available_slots = filter_conflicts(slots, all_appointments, doctor['id'])

            # Track morning/afternoon availability
            for slot in available_slots:
                if slot.hour < 12:
                    morning_available = True
                else:
                    afternoon_available = True

        # Add to results if available
        if morning_available or afternoon_available:
            status = determine_status(morning_available, afternoon_available, time_preference)
            if status:
                available_dates.append({
                    "date": current_day.strftime("%Y-%m-%d"),
                    "weekday": current_day.strftime("%A"),
                    "status": status
                })

    return available_dates[:5]  # Return up to 5 dates
```

### Safety Net: Extended Search

If no availability found in initial window, automatically extend search:

```python
MAX_LOOKAHEAD_WEEKS = 8  # 56 days max

if not available_dates:
    # Extend search window
    extended_start = start_date + timedelta(days=date_range)

    for week in range(MAX_LOOKAHEAD_WEEKS):
        window_start = extended_start + timedelta(weeks=week)
        window_end = window_start + timedelta(days=7)

        # Scan this week
        dates = scan_window(window_start, window_end, ...)

        if dates:
            return dates

    # Nothing found in 8 weeks
    return {"message": "No availability found in the next 2 months."}
```

## get_slots_for_day Algorithm

Returns specific time slots for a chosen date:

```python
async def get_slots_for_day(payload):
    target_date = parse_date(params.get("date"))
    time_preference = params.get("time_preference", "any")
    doctor_id = params.get("doctor_id")

    slots = []

    for doctor in active_doctors:
        if doctor_id and doctor['id'] != doctor_id:
            continue

        schedule = get_schedule(doctor['id'], target_date)
        if not schedule:
            continue

        if has_exception(doctor['id'], target_date):
            continue

        doctor_slots = generate_slots(schedule, target_date)
        available_slots = filter_conflicts(doctor_slots, appointments, doctor['id'])
        available_slots = filter_time_preference(available_slots, time_preference)

        for slot in available_slots:
            slots.append({
                "time": slot.strftime("%I:%M %p"),  # "09:30 AM"
                "doctor_name": f"Dr. {doctor['last_name']}",
                "doctor_id": doctor['id']
            })

    # Sort by time
    slots.sort(key=lambda x: x['time'])

    return slots
```

## Business Constraints

| Constraint | Value | Enforced In |
|------------|-------|-------------|
| Slot duration | 30 minutes | `SLOT_DURATION_MINUTES` constant |
| Max lookahead | 8 weeks (56 days) | `MAX_LOOKAHEAD_WEEKS` constant |
| Default search range | 7 days | `date_range` default parameter |
| Results limit | 5 dates | `available_dates[:5]` |
| Only future slots | Yes | `slot_cursor > now` check |
| Only scheduled conflicts | Yes | `status = 'scheduled'` filter |

## Edge Cases

### No Availability Record for Doctor
- **Behavior**: Doctor is skipped entirely for that day
- **Impact**: Slots from other doctors still available

### Exception Date Exists
- **Behavior**: Doctor excluded from that date
- **Impact**: Other doctors' slots still available

### All Slots Booked
- **Behavior**: `find_available_dates` extends search forward
- **Limit**: Up to 8 weeks ahead
- **Message**: "I couldn't find any [time_pref] availability for the next 2 months."

### DST Transition Days
- **Handled by**: `CLINIC_TIMEZONE.localize()`
- **Strategy**: Trust wall-clock time, handle DST automatically
- **See**: [TIMEZONE.md](TIMEZONE.md) for details

### Past Slots
- **Behavior**: Automatically filtered out
- **Check**: `slot_cursor > datetime.now(CLINIC_TIMEZONE)`

### Same-Day Booking
- **Allowed**: Yes, if slot is in future
- **Example**: At 10:30 AM, 11:00 AM slot is available

## Performance Considerations

1. **Bulk Fetch**: Data is fetched once per search, not per day/doctor
2. **In-Memory Filtering**: Slots filtered in Python, not SQL
3. **Early Exit**: Safety net loop breaks as soon as dates found
4. **Result Limit**: Only 5 dates returned regardless of how many found
