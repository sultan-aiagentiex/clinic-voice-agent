---
related_docs:
  - OVERVIEW.md
  - ../api/TWILIO_API.md
  - ../api/WEBHOOK_API.md
---

# Data Flow Documentation

This document describes how data flows through the clinic voice agent system.

## Voice Call Flow (End-to-End)

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                          COMPLETE CALL LIFECYCLE                             │
└──────────────────────────────────────────────────────────────────────────────┘

1. CALL INITIATION
   Patient dials ──► Twilio ──► POST /api/twilio/voice
                                      │
                                      ▼
                               Validate signature
                                      │
                                      ▼
                               Return TwiML
                               <Connect><Stream>
                                      │
                                      ▼
2. WEBSOCKET SETUP
   Twilio ──────────► WS /api/twilio/media-stream
                                      │
                                      ▼
                          Check single-use stream token
                          (refuse the stream if invalid)
                                      │
                                      ▼
                          Create session state:
                          • session_id (UUID)
                          • audio_buffer
                          • transcript
                                      │
                                      ▼
3. INITIAL GREETING
   Backend ──► Dialogflow CX ──► "Hello" text
                                      │
                                      ▼
                          Dialogflow returns:
                          • Response text
                          • TTS audio (mulaw)
                                      │
                                      ▼
   Backend ──► Twilio ──► Patient hears greeting

4. CONVERSATION LOOP
   ┌─────────────────────────────────────────────────────────────────────┐
   │                                                                     │
   │  Patient speaks ──► Twilio ──► Backend (audio chunks)              │
   │                                      │                              │
   │                                      ▼                              │
   │                          Buffer audio + silence detection           │
   │                          (RMS > 500, 1.2s silence)                 │
   │                                      │                              │
   │                                      ▼                              │
   │                          Send audio to Dialogflow CX               │
   │                                      │                              │
   │                                      ▼                              │
   │                          Dialogflow processes:                      │
   │                          • STT (speech-to-text)                    │
   │                          • Intent recognition                       │
   │                          • Entity extraction                        │
   │                                      │                              │
   │                          ┌───────────┴───────────┐                 │
   │                          │                       │                  │
   │                          ▼                       ▼                  │
   │                    No webhook            Webhook needed             │
   │                    (simple response)     (business logic)           │
   │                          │                       │                  │
   │                          │                       ▼                  │
   │                          │              POST /api/webhook           │
   │                          │              or POST /api/tools/*        │
   │                          │                       │                  │
   │                          │                       ▼                  │
   │                          │              Service processing          │
   │                          │              (appointment_service,       │
   │                          │               patient_service)           │
   │                          │                       │                  │
   │                          │                       ▼                  │
   │                          │              Database queries            │
   │                          │              (Supabase)                  │
   │                          │                       │                  │
   │                          │                       ▼                  │
   │                          │              Return response             │
   │                          │              + session params            │
   │                          │                       │                  │
   │                          └───────────┬───────────┘                 │
   │                                      │                              │
   │                                      ▼                              │
   │                          Dialogflow generates TTS                   │
   │                                      │                              │
   │                                      ▼                              │
   │  Patient hears ◄── Twilio ◄── Backend (stream audio)              │
   │                                                                     │
   │  [Loop continues until call ends]                                  │
   └─────────────────────────────────────────────────────────────────────┘

5. CALL END
   Patient hangs up ──► Twilio ──► WebSocket close
                                      │
                                      ▼
                          Save transcript to Supabase
                                      │
                                      ▼
                          Log call details
```

## Request/Response Flows

### Booking an Appointment

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         APPOINTMENT BOOKING FLOW                            │
└─────────────────────────────────────────────────────────────────────────────┘

Step 1: Find Available Dates
──────────────────────────────
User: "I'd like to book an appointment for next week"

Dialogflow CX                    Backend                      Supabase
     │                              │                            │
     │ Tool: findAvailableDates     │                            │
     │ ─────────────────────────►   │                            │
     │                              │ SELECT * FROM doctors      │
     │                              │ WHERE status='active'      │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │                              │ SELECT * FROM              │
     │                              │ doctor_availability        │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │                              │ SELECT * FROM              │
     │                              │ doctor_exceptions          │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │                              │ SELECT * FROM appointments │
     │                              │ WHERE status='scheduled'   │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │  available_dates: [...]      │ [Generate slots,           │
     │ ◄─────────────────────────── │  check conflicts]          │
     │                              │                            │

Step 2: Get Slots for Selected Day
──────────────────────────────────
User: "Thursday works"

Dialogflow CX                    Backend                      Supabase
     │                              │                            │
     │ Tool: getSlotsForDay         │                            │
     │ date: "2026-01-30"           │                            │
     │ ─────────────────────────►   │                            │
     │                              │ [Same queries as above     │
     │                              │  but for single day]       │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │  daily_slots: [              │                            │
     │    {time: "9:00 AM", ...}    │                            │
     │    {time: "9:30 AM", ...}    │                            │
     │  ]                           │                            │
     │ ◄─────────────────────────── │                            │

Step 3: Book Appointment
───────────────────────
User: "9:30 AM please"

Dialogflow CX                    Backend                      Supabase
     │                              │                            │
     │ Tool: bookAppointment        │                            │
     │ patient_id: "uuid"           │                            │
     │ appointment_time: "..."      │                            │
     │ doctor_id: "uuid"            │                            │
     │ ─────────────────────────►   │                            │
     │                              │ [Parse datetime,           │
     │                              │  convert to UTC]           │
     │                              │                            │
     │                              │ INSERT INTO appointments   │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │  "Booked for Thursday..."    │                            │
     │ ◄─────────────────────────── │                            │
```

### Patient Lookup

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           PATIENT LOOKUP FLOW                               │
└─────────────────────────────────────────────────────────────────────────────┘

User: "Existing patient"
Agent: "Is your phone number 416-555-0123?"
User: "Yes"
Agent: "Please spell your first and last name."
User: "J-O-H-N, S-M-I-T-H"

Dialogflow CX                    Backend                      Supabase
     │                              │                            │
     │ Tool: searchPatient          │                            │
     │ phone_number: "+14165550123" │                            │
     │ first_name: "John"           │                            │
     │ last_name: "Smith"           │                            │
     │ ─────────────────────────►   │                            │
     │                              │ [Normalize phone]          │
     │                              │                            │
     │                              │ SELECT * FROM patients     │
     │                              │ WHERE phone='+14165550123' │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │                              │ [Full name must match too] │
     │                              │                            │
     │                              │ [If found, get last appt]  │
     │                              │ SELECT doctor_id FROM      │
     │                              │ appointments WHERE         │
     │                              │ patient_id=... ORDER BY    │
     │                              │ datetime DESC LIMIT 1      │
     │                              │ ──────────────────────────►│
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │  patient_id: "uuid"          │                            │
     │  first_name: "John"          │                            │
     │  last_doctor_id: "uuid"      │                            │
     │  last_doctor_name: "Dr. W"   │                            │
     │  status: "existing_patient"  │                            │
     │ ◄─────────────────────────── │                            │

Agent: "Welcome back, John. I see your last visit was with Dr. Williams..."
```

## Data Transformations

### Timezone Conversion

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        TIMEZONE TRANSFORMATION                              │
└─────────────────────────────────────────────────────────────────────────────┘

INPUT (User says):
"Thursday at 10 AM"

DIALOGFLOW EXTRACTION:
{
  "year": 2026,
  "month": 1,
  "day": 30,
  "hours": 10,
  "minutes": 0
}

BACKEND PROCESSING:
1. Parse: datetime(2026, 1, 30, 10, 0)
2. Strip TZ: datetime(2026, 1, 30, 10, 0) naive
3. Localize: 2026-01-30 10:00:00 EST (America/Toronto)
4. Convert: 2026-01-30 15:00:00 UTC

DATABASE STORAGE:
appointment_datetime: "2026-01-30T15:00:00+00:00"

DISPLAY (back to user):
1. Parse UTC: 2026-01-30 15:00:00 UTC
2. Convert: 2026-01-30 10:00:00 EST
3. Format: "Thursday, January 30th at 10:00 AM"
```

### Phone Number Normalization

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        PHONE NORMALIZATION                                  │
└─────────────────────────────────────────────────────────────────────────────┘

INPUT VARIANTS:
- "4165550123"
- "(416) 555-0123"
- "416-555-0123"
- "+1-416-555-0123"
- {"original": "416-555-0123", "formatted": "+1 416-555-0123"}

NORMALIZATION PROCESS:
1. Extract string from object if needed
2. Parse with phonenumbers library (region: CA)
3. Validate number
4. Format to E.164

OUTPUT:
"+14165550123"
```

## Session State Management

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                      SESSION PARAMETER FLOW                                 │
└─────────────────────────────────────────────────────────────────────────────┘

Turn 1: Patient Lookup
──────────────────────
Dialogflow → Backend:
  sessionInfo.parameters: {
    user_phone: "+14165550123"
  }

Backend → Dialogflow:
  sessionInfo.parameters: {
    patient_id: "uuid-patient",
    first_name: "John",
    last_doctor_id: "uuid-doctor",
    last_doctor_name: "Dr. Williams",
    status: "existing_patient"
  }

Turn 2: Visit Reason
────────────────────
Dialogflow → Backend:
  sessionInfo.parameters: {
    patient_id: "uuid-patient",        // Persisted
    first_name: "John",                // Persisted
    visit_reason: "annual checkup",    // New from user
    is_emergency: false                // New from user
  }

Turn 3: Find Availability
─────────────────────────
Dialogflow → Backend:
  sessionInfo.parameters: {
    patient_id: "uuid-patient",
    visit_reason: "annual checkup",
    time_preference: "morning"         // From user
  }

Backend → Dialogflow:
  sessionInfo.parameters: {
    available_dates: [
      {date: "2026-01-30", status: "All Day"},
      {date: "2026-01-31", status: "Morning Only"}
    ]
  }

Turn 4: Get Slots
─────────────────
Dialogflow → Backend:
  sessionInfo.parameters: {
    selected_date: "2026-01-30",
    time_preference: "morning"
  }

Backend → Dialogflow:
  sessionInfo.parameters: {
    daily_slots: [
      {time: "09:00 AM", doctor_name: "Dr. Williams", doctor_id: "uuid"},
      {time: "09:30 AM", doctor_name: "Dr. Williams", doctor_id: "uuid"}
    ]
  }

Turn 5: Book
────────────
Dialogflow → Backend:
  sessionInfo.parameters: {
    patient_id: "uuid-patient",
    selected_time: "2026-01-30T09:30:00",
    selected_slot: {doctor_id: "uuid", ...},
    visit_reason: "annual checkup"
  }

Backend → Dialogflow:
  sessionInfo.parameters: {
    appointment_id: "uuid-appointment",
    confirmation_code: "12345"
  }
```

## Error Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           ERROR HANDLING FLOW                               │
└─────────────────────────────────────────────────────────────────────────────┘

Database Error:
───────────────
Dialogflow                      Backend                      Supabase
     │                              │                            │
     │ Tool: bookAppointment        │                            │
     │ ─────────────────────────►   │                            │
     │                              │ INSERT INTO appointments   │
     │                              │ ──────────────────────────►│
     │                              │         ✗ Error            │
     │                              │ ◄──────────────────────────│
     │                              │                            │
     │                              │ [Log error]                │
     │                              │ [Return friendly message]  │
     │                              │                            │
     │  fulfillmentResponse: {      │                            │
     │    messages: [{              │                            │
     │      text: "I'm having       │                            │
     │      trouble right now..."   │                            │
     │    }]                        │                            │
     │  }                           │                            │
     │ ◄─────────────────────────── │                            │

Validation Error:
─────────────────
Dialogflow                      Backend
     │                              │
     │ Tool: bookAppointment        │
     │ (missing patient_id)         │
     │ ─────────────────────────►   │
     │                              │
     │                              │ [Validate request]
     │                              │ [Missing required field]
     │                              │
     │  fulfillmentResponse: {      │
     │    messages: [{              │
     │      text: "I need your      │
     │      profile to book..."     │
     │    }]                        │
     │  }                           │
     │ ◄─────────────────────────── │
```

## Logging Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              LOGGING FLOW                                   │
└─────────────────────────────────────────────────────────────────────────────┘

Request Received
       │
       ▼
┌──────────────────┐
│ Log: Request     │
│ • Method: POST   │
│ • Path: /api/... │
└────────┬─────────┘
         │
         ▼
┌──────────────────┐
│ PII Redaction    │
│ • Phone → [PHONE]│
│ • Email → [EMAIL]│
│ • OHIP → [OHIP]  │
└────────┬─────────┘
         │
         ▼
┌──────────────────┐
│ Process Request  │
└────────┬─────────┘
         │
         ▼
┌──────────────────┐
│ Log: Response    │
│ • Status: 200    │
│ • Duration: 45ms │
└────────┬─────────┘
         │
         ▼
   Cloud Logging
```
