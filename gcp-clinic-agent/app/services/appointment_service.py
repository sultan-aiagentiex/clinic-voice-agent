from datetime import date, datetime, timedelta, time
from dateutil import parser as dateutil_parser
import pytz
import re
import uuid
from typing import List, Dict, Any, Optional
from app.db.supabase_client import get_supabase
from app.schemas.dialogflow import WebhookRequest
from app.core.logging import describe_error
from app.services.patient_service import NOT_VERIFIED_MESSAGE, find_verified_patients
from app.services.utils import get_param
import logging

logger = logging.getLogger(__name__)

# Constants
CLINIC_TIMEZONE = pytz.timezone('America/Toronto')
SLOT_DURATION_MINUTES = 30
MAX_DAYS_TO_SCAN = 60
SLOT_TAKEN_MESSAGE = "That time is not available. Use getSlotsForDay again and offer another time."
# PostgreSQL's exclusion_violation, raised by the appointments_no_overlap constraint
OVERLAP_ERROR_CODE = "23P01"
UNKNOWN_DOCTOR_MESSAGE = "That doctor ID doesn't exist. Use a doctor_id returned by getSlotsForDay, searchDoctor or searchPatient."

def parse_dialogflow_datetime(param: Any) -> str:
    """
    Parses Dialogflow's sys.date-time parameter which can be a string or a dictionary.
    Returns an ISO 8601 string.
    """
    if isinstance(param, str):
        return param
    
    if isinstance(param, dict):
        # Handle {year, month, day, hours, minutes...}
        if all(k in param for k in ('year', 'month', 'day', 'hours')):
            dt = datetime(
                int(param['year']), 
                int(param['month']), 
                int(param['day']), 
                int(param['hours']), 
                int(param.get('minutes', 0))
            )
            # Assume clinic timezone for explicit date-time components
            dt = CLINIC_TIMEZONE.localize(dt)
            return dt.isoformat()


def _default_date_base(fallback_date: Any) -> datetime:
    """Naive datetime at 00:00 for the fallback date (or today, clinic tz)."""
    base = None
    if isinstance(fallback_date, datetime):
        base = fallback_date
    elif isinstance(fallback_date, str) and fallback_date.strip():
        try:
            base = datetime.fromisoformat(fallback_date.strip())
        except ValueError:
            base = None
    if base is None:
        base = datetime.now(CLINIC_TIMEZONE)
    return base.replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)


def normalize_appointment_time(raw_appt: Any, fallback_date: Any = None) -> datetime:
    """
    Normalize an appointment time into a NAIVE datetime in clinic wall-clock terms.

    Accepts ISO 8601 strings ("2026-06-12T09:00:00"), the human times the LLM tends
    to produce ("09:00 AM", "9am", "2pm", "14:00", "9:30"), and Dialogflow date
    dicts. For a bare time, `fallback_date` ("YYYY-MM-DD" or datetime) supplies the
    date. Raises ValueError if it cannot be parsed.
    """
    if isinstance(raw_appt, dict):
        iso = parse_dialogflow_datetime(raw_appt)
        if not iso:
            raise ValueError(f"Unrecognized date-time object: {raw_appt}")
        return datetime.fromisoformat(iso).replace(tzinfo=None)

    s = str(raw_appt).strip()
    if not s:
        raise ValueError("Empty appointment time")

    # Fast path: already ISO 8601.
    try:
        return datetime.fromisoformat(s).replace(tzinfo=None)
    except ValueError:
        pass

    # Flexible parse for human formats; fill the missing date from fallback_date.
    try:
        parsed = dateutil_parser.parse(s, default=_default_date_base(fallback_date))
    except (ValueError, OverflowError, TypeError) as e:
        raise ValueError(f"Could not parse appointment time {s!r}: {e}")
    return parsed.replace(tzinfo=None)


def is_missing_date(raw_appt: Any) -> bool:
    """True for text such as "3 PM" or "Tuesday at 3", which doesn't say the full date."""
    if not isinstance(raw_appt, str):
        return False
    try:
        # The parser fills any missing part from the default, so the two results differ
        first, second = (dateutil_parser.parse(raw_appt, default=default).date()
                         for default in (datetime(2000, 1, 1), datetime(2001, 2, 2)))
    except (ValueError, OverflowError, TypeError):
        return False
    return first != second


def is_utc_time(raw_appt: Any) -> bool:
    """True for a time marked as UTC, such as "2026-12-28T19:00:00Z"."""
    return isinstance(raw_appt, str) and bool(re.search(r"\d(Z|[+-]00:?00)$", raw_appt.strip(), re.IGNORECASE))


def parse_clock_time(text: str) -> Optional[time]:
    """Read a plain time such as "15:00", "3 PM" or "14h30"; None for anything else."""
    match = re.fullmatch(r"(\d{1,2})(?:[:h](\d{2})?(?::\d{2})?)?\s*(am|pm)?", text.strip().lower().replace(".", ""))
    if not match or text.strip().isdigit():
        return None
    hour, minute, half = int(match[1]), int(match[2] or 0), match[3]
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    return time(hour, minute) if hour < 24 and minute < 60 else None


def slots_near(slots: List[Dict[str, Any]], wanted: time) -> List[Dict[str, Any]]:
    """The slots at the wanted time, or at the two closest times if it is taken."""
    def distance(slot):
        start = slot["datetime"]
        return abs((start.hour * 60 + start.minute) - (wanted.hour * 60 + wanted.minute))

    closest = sorted({s["datetime"]: distance(s) for s in slots}.items(), key=lambda item: item[1])
    if not closest:
        return []
    keep = {when for when, _ in closest[: 1 if closest[0][1] == 0 else 2]}
    return [s for s in slots if s["datetime"] in keep]


def day_start(day: date) -> datetime:
    """Midnight at the clinic."""
    return CLINIC_TIMEZONE.localize(datetime.combine(day, time()))


def shifts_on(availabilities: List[Dict[str, Any]], doctor_id: str, day: date) -> List[tuple]:
    """The doctor's working hours on `day`, as (start, end). A split day has several."""
    db_day_of_week = (day.weekday() + 1) % 7
    day_str = day.isoformat()
    shifts = []
    for row in availabilities:
        if row["doctor_id"] != doctor_id or row["day_of_week"] != db_day_of_week:
            continue
        if (row.get("effective_from") or day_str) > day_str or (row.get("effective_until") or day_str) < day_str:
            continue
        shifts.append(tuple(
            CLINIC_TIMEZONE.localize(datetime.combine(day, time.fromisoformat(row[key])))
            for key in ("start_time", "end_time")
        ))
    return shifts


def load_calendar(supabase, first_day: date, last_day: date) -> Dict[str, Any]:
    """Working hours, days off and booked times from `first_day` to `last_day` inclusive."""
    availabilities = supabase.table("doctor_availability").select("*").eq("is_active", True).execute().data
    exceptions = supabase.table("doctor_exceptions").select("*")\
        .gte("exception_date", first_day.isoformat()).lte("exception_date", last_day.isoformat()).execute().data
    appointments = supabase.table("appointments").select("appointment_datetime, duration_minutes, doctor_id")\
        .eq("status", "scheduled")\
        .gte("appointment_datetime", day_start(first_day).astimezone(pytz.utc).isoformat())\
        .lt("appointment_datetime", day_start(last_day + timedelta(days=1)).astimezone(pytz.utc).isoformat())\
        .execute().data

    booked: Dict[str, List[tuple]] = {}
    for appt in appointments:
        start = datetime.fromisoformat(appt["appointment_datetime"].replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = pytz.utc.localize(start)
        length = timedelta(minutes=appt["duration_minutes"] or SLOT_DURATION_MINUTES)
        booked.setdefault(appt["doctor_id"], []).append((start, start + length))

    return {
        "availabilities": availabilities,
        "days_off": {(e["doctor_id"], e["exception_date"]) for e in exceptions},
        "booked": booked,
    }


def free_slots_on(calendar: Dict[str, Any], day: date, doctors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every free slot on `day` for the given doctors, sorted by time."""
    now = datetime.now(CLINIC_TIMEZONE)
    length = timedelta(minutes=SLOT_DURATION_MINUTES)
    found_slots = []

    for doctor in doctors:
        doc_id = doctor["id"]
        if (doc_id, day.isoformat()) in calendar["days_off"]:
            continue
        booked = calendar["booked"].get(doc_id, [])
        for start, end in shifts_on(calendar["availabilities"], doc_id, day):
            while start + length <= end:
                if start > now and not any(start < b_end and start + length > b_start for b_start, b_end in booked):
                    found_slots.append({
                        "time": start.strftime("%I:%M %p"),
                        "doctor_name": f"Dr. {doctor['last_name']}",
                        "doctor_id": doc_id,
                        "datetime": start
                    })
                start += length

    found_slots.sort(key=lambda s: s["datetime"])
    return found_slots


def find_free_slots(supabase, day: datetime, doctors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    List every free slot on `day` for the given doctors, sorted by time.

    The slot list, the date search and booking all share this logic, so a time can
    only be booked if it would also be offered: inside the doctor's hours, not on a
    day off, in the future and not already taken.
    """
    return free_slots_on(load_calendar(supabase, day.date(), day.date()), day.date(), doctors)


async def book_appointment(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Books an appointment.
    Expects 'selected_slot_index' or 'selected_time' in parameters.
    """
    try:
        supabase = get_supabase()
        session_params = payload.get("sessionInfo", {}).get("parameters", {})
        
        # In a real agent, we'd parse the user's choice against 'available_slots'
        # For this migration, we'll assume the agent passed the ISO string directly or we pick the first one
        # Let's assume the parameter 'appointment_time' is passed as ISO
        
        # Prefer 'selected_time' (from the confirmation step) over 'appointment_time' (the initial request)
        raw_appt = session_params.get("selected_time") or session_params.get("appointment_time")
        raw_phone = session_params.get("phone_number")
        patient_id = session_params.get("patient_id")
        doctor_id = session_params.get("doctor_id")
        
        if not raw_appt:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need an appointment time to book."]}}]
                }
            }

        if not patient_id and not raw_phone:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need your phone number to book."]}}]
                }
            }
            
        # Parse the appointment time. The LLM may pass a full ISO string, a human
        # time ("09:00 AM", "9am", "14:00"), or a Dialogflow dict; for a bare time
        # we fill the date from the slot date the caller already chose.
        fallback_date = session_params.get("date") or session_params.get("selected_date")
        if is_utc_time(raw_appt):
            # Reading 19:00Z as 7 PM would book the wrong time, so ask again instead
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["Nothing was booked. Send appointment_time again as the clinic's local time with no Z or offset, e.g. 2026-01-30T14:00:00 for 2 PM."]}}]
                }
            }
        if not fallback_date and is_missing_date(raw_appt):
            # Assuming today could book the wrong day
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["Nothing was booked. Send appointment_time again with the full date, e.g. 2026-01-30T14:00:00 for January 30 at 2 PM."]}}]
                }
            }
        try:
            # FORCE CLINIC TIMEZONE STRATEGY:
            # Trust the "wall clock" time (e.g. 10:30) rather than any offset Dialogflow
            # attaches (which can be wrong due to DST). normalize_appointment_time returns
            # a naive datetime; we localize it to the clinic tz, then store as UTC.
            dt_naive = normalize_appointment_time(raw_appt, fallback_date)
            dt_local = CLINIC_TIMEZONE.localize(dt_naive)
            dt_utc = dt_local.astimezone(pytz.utc)
            appt_iso = dt_utc.isoformat()

            logger.info(f"Booking appointment: Raw={raw_appt}, Local={dt_local}, UTC={appt_iso}")
        except Exception as e:
            logger.error(f"Date parsing error: {e}")
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I didn't catch the time correctly. Could you say it again?"]}}]
                }
            }

        # 1. Get Patient ID (if not provided)
        if not patient_id:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I can't book an appointment without your profile. Let's get you registered first."]}}],
                },
                "sessionInfo": {
                    "parameters": {
                        "status": "new_patient"
                    }
                }
            }

        # 2. Insert Appointment
        
        # Check for preferred doctor if not explicitly provided
        if not doctor_id and session_params.get("prefer_last_doctor") and session_params.get("last_doctor_id"):
            doctor_id = session_params.get("last_doctor_id")
            logger.info(f"Using preferred last doctor: {doctor_id}")

        # The doctor must exist and be free. Never swap in another doctor silently:
        # the patient would be told one name and booked with another.
        doctors = supabase.table("doctors").select("*").eq("status", "active").execute().data
        if doctor_id:
            doctors = [d for d in doctors if d["id"] == doctor_id]
            if not doctors:
                logger.warning("Booking refused: unknown or inactive doctor_id")
                return {
                    "fulfillmentResponse": {
                        "messages": [{"text": {"text": [UNKNOWN_DOCTOR_MESSAGE]}}]
                    }
                }

        # With no doctor given, any doctor who is free at that time will do
        slot = next((s for s in find_free_slots(supabase, dt_local, doctors) if s["datetime"] == dt_local), None)
        if not slot:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [SLOT_TAKEN_MESSAGE]}}]
                }
            }
        doctor_id = slot["doctor_id"]

        # 1. Capture Raw Notes
        visit_reason = session_params.get("visit_reason") or "No reason provided"

        # 2. Determine Appointment Type
        is_emergency = session_params.get("is_emergency", False)
        # Check if string "true" or boolean True
        if isinstance(is_emergency, str) and is_emergency.lower() == "true":
            is_emergency = True

        # The database only accepts regular, emergency and follow_up.
        if is_emergency:
            appt_type = "emergency"
        elif "follow" in visit_reason.lower():
            appt_type = "follow_up"
        else:
            appt_type = "regular"

        new_appt = {
            "patient_id": patient_id,
            "doctor_id": doctor_id,
            "appointment_datetime": appt_iso,
            "duration_minutes": 30,
            "status": "scheduled",
            "appointment_type": appt_type,
            "notes": visit_reason
        }

        try:
            res = supabase.table("appointments").insert(new_appt).execute()
        except Exception as e:
            if getattr(e, "code", None) != OVERLAP_ERROR_CODE:
                raise
            # Someone else booked this time after the check above
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [SLOT_TAKEN_MESSAGE]}}]
                }
            }
        if not res.data:
            raise Exception("Appointment insert returned no data")

        appointment_id = res.data[0].get("id")
        confirmation_code = str(appointment_id)[:8] if appointment_id else None

        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": [f"Great. I've booked your appointment with {slot['doctor_name']} on {dt_local.strftime('%A, %B')} {dt_local.day} at {dt_local.strftime('%I:%M %p').lstrip('0')}."]}}]
            },
            "sessionInfo": {
                "parameters": {
                    "booking_status": "confirmed",
                    "confirmation_code": confirmation_code,
                    "doctor_name": slot["doctor_name"],
                }
            }
        }

    except Exception as e:
        logger.error(f"Error in book_appointment: {describe_error(e)}")
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I encountered an error while booking. Please try again."]}}]
            }
        }

async def search_appointment(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Searches for upcoming appointments for a patient.
    """
    try:
        supabase = get_supabase()
        raw_phone = get_param(payload, "phone_number")

        if not raw_phone:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need your phone number to find your appointment."]}}]
                }
            }

        first_name = get_param(payload, "first_name")
        last_name = get_param(payload, "last_name")
        if not first_name or not last_name:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need your first and last name to find your appointment."]}}]
                }
            }

        try:
            patients = find_verified_patients(supabase, raw_phone, first_name, last_name)
        except ValueError:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["That phone number doesn't look right. Can you repeat it?"]}}]
                }
            }

        if not patients:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [NOT_VERIFIED_MESSAGE]}}]
                }
            }

        # Find upcoming appointments
        now_str = datetime.now(CLINIC_TIMEZONE).isoformat()
        
        appts_res = supabase.table("appointments")\
            .select("id, appointment_datetime, doctor_id")\
            .in_("patient_id", [p["id"] for p in patients])\
            .eq("status", "scheduled")\
            .gte("appointment_datetime", now_str)\
            .order("appointment_datetime")\
            .execute()

        if not appts_res.data:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I don't see any upcoming appointments for you."]}}]
                }
            }

        doctors = supabase.table("doctors").select("id, last_name").execute().data
        doctor_names = {d["id"]: f"Dr. {d['last_name']}" for d in doctors}

        appointments = []
        spoken = []
        for appt in appts_res.data:
            when = datetime.fromisoformat(appt["appointment_datetime"].replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = pytz.utc.localize(when)
            when = when.astimezone(CLINIC_TIMEZONE)
            doctor_name = doctor_names.get(appt["doctor_id"])
            appointments.append({
                "appointment_id": appt["id"],
                # Clinic local time, so the agent never has to convert from UTC
                "appointment_time": when.strftime("%Y-%m-%dT%H:%M:%S"),
                "doctor_id": appt["doctor_id"],
                "doctor_name": doctor_name,
            })
            spoken.append(when.strftime("%B %d at %I:%M %p") + (f" with {doctor_name}" if doctor_name else ""))

        if len(spoken) == 1:
            message = f"I found an appointment on {spoken[0]}."
        else:
            message = f"I found {len(spoken)} appointments: {'; '.join(spoken)}."

        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": [message]}}]
            },
            "sessionInfo": {
                "parameters": {**appointments[0], "appointments": appointments}
            }
        }

    except Exception as e:
        logger.error(f"Error in search_appointment: {describe_error(e)}")
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I'm having trouble looking up your appointment."]}}]
            }
        }

async def cancel_appointment(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Cancels an appointment, only if it belongs to the verified caller.
    """
    try:
        supabase = get_supabase()
        session_params = payload.get("sessionInfo", {}).get("parameters", {})
        appt_id = session_params.get("appointment_id")
        
        if not appt_id:
            # If no ID, try to search first (or ask user to search)
            # For now, assume flow ensures search happened first
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need to find the appointment first. What is your phone number?"]}}]
                }
            }

        raw_phone = get_param(payload, "phone_number")
        first_name = get_param(payload, "first_name")
        last_name = get_param(payload, "last_name")
        if not raw_phone or not first_name or not last_name:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need your phone number and your first and last name to cancel an appointment."]}}]
                }
            }

        try:
            patients = find_verified_patients(supabase, raw_phone, first_name, last_name)
        except ValueError:
            patients = []
        if not patients:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [NOT_VERIFIED_MESSAGE]}}]
                }
            }

        # The patient filter is what stops one caller cancelling another's visit
        res = supabase.table("appointments")\
            .update({"status": "cancelled"})\
            .eq("id", appt_id)\
            .in_("patient_id", [p["id"] for p in patients])\
            .eq("status", "scheduled")\
            .execute()
        
        if res.data:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I have cancelled your appointment."]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "appointment_id": None, # Clear it
                        "appointment_time": None
                    }
                }
            }
        else:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I couldn't find that appointment to cancel."]}}]
                }
            }

    except Exception as e:
        logger.error(f"Error in cancel_appointment: {describe_error(e)}")
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I encountered an error while cancelling. Please try again."]}}]
            }
        }

async def search_doctor(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Searches for a doctor by name.
    """
    try:
        supabase = get_supabase()
        session_params = payload.get("sessionInfo", {}).get("parameters", {})
        name_query = session_params.get("doctor_name")
        
        if not name_query:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["Who is the doctor you are looking for?"]}}]
                }
            }
            
        # Clean up name (remove "Dr." etc)
        clean_name = name_query.replace("Dr.", "").replace("Dr ", "").strip()
        
        # Search
        res = supabase.table("doctors").select("id, first_name, last_name").ilike("last_name", f"%{clean_name}%").eq("status", "active").execute()
        
        if not res.data:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [f"I couldn't find a doctor named {name_query}."]}}]
                }
            }
            
        # Found matches
        doctors = res.data
        if len(doctors) == 1:
            doc = doctors[0]
            full_name = f"Dr. {doc['first_name']} {doc['last_name']}"
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [f"I found {full_name}."]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "doctor_id": doc['id'],
                        "doctor_name": full_name
                    }
                }
            }
        else:
            # Multiple matches - for now just pick first or list them
            # Ideally we'd ask for clarification, but let's keep it simple
            doc = doctors[0]
            full_name = f"Dr. {doc['first_name']} {doc['last_name']}"
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [f"I found multiple doctors. Did you mean {full_name}?"]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "doctor_id": doc['id'],
                        "doctor_name": full_name
                    }
                }
            }

    except Exception as e:
        logger.error(f"Error in search_doctor: {describe_error(e)}")
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I had trouble looking up the doctor."]}}]
            }
        }

async def find_available_dates(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Tool 1: Scans for days with availability matching broad criteria.
    Returns a summary of dates (e.g., "2024-01-05: Morning Only").
    """
    try:
        supabase = get_supabase()
        session_params = payload.get("sessionInfo", {}).get("parameters", {})
        
        # 1. Parse Parameters
        start_date_param = session_params.get("start_date") or session_params.get("date")
        date_range_param = session_params.get("date_range", "7") # Default 7 days
        time_pref = (session_params.get("time_preference") or "any").lower() # morning, afternoon, any
        doctor_id_param = session_params.get("doctor_id")

        now = datetime.now(CLINIC_TIMEZONE)
        
        if start_date_param:
            try:
                iso_str = parse_dialogflow_datetime(start_date_param)
                dt = datetime.fromisoformat(iso_str)
                start_date = CLINIC_TIMEZONE.localize(dt.replace(tzinfo=None))
            except:
                start_date = now
        else:
            start_date = now

        if start_date < now: start_date = now
        
        try:
            days_to_scan = min(max(int(date_range_param), 1), MAX_DAYS_TO_SCAN)
        except (TypeError, ValueError):
            days_to_scan = 7

        # --- SMART LOGIC: The "Safety Net" ---
        # If the user asks for a specific date (e.g. "Jan 15"), we scan AROUND it (±7 days).
        # If they ask for "Next week" (start_date=now), we scan forward.
        # If we find NOTHING in the window, we keep looking forward until we find SOMETHING (up to 60 days).
        
        search_window_start = start_date
        search_window_end = start_date + timedelta(days=days_to_scan)
        
        # If user provided a specific date in the future (not today), let's look a bit before it too
        if start_date > now + timedelta(days=1):
             search_window_start = start_date - timedelta(days=3)
             if search_window_start < now: search_window_start = now
        
        # 2. Scan the window. If it has nothing, keep looking further ahead.
        doctors = supabase.table("doctors").select("*").eq("status", "active").execute().data
        if doctor_id_param:
            doctors = [d for d in doctors if d['id'] == doctor_id_param]
        if not doctors:
            return {"fulfillmentResponse": {"messages": [{"text": {"text": ["No doctors found."]}}]}}

        MAX_LOOKAHEAD_WEEKS = 8
        first_day, last_day = search_window_start.date(), search_window_end.date()
        available_dates = []

        for _ in range(MAX_LOOKAHEAD_WEEKS):
            calendar = load_calendar(supabase, first_day, last_day)
            for offset in range((last_day - first_day).days + 1):
                day = first_day + timedelta(days=offset)
                hours = [slot["datetime"].hour for slot in free_slots_on(calendar, day, doctors)]
                has_morning = any(hour < 12 for hour in hours)
                has_afternoon = any(hour >= 12 for hour in hours)

                status_str = None
                if time_pref == "morning":
                    status_str = "Morning" if has_morning else None
                elif time_pref == "afternoon":
                    status_str = "Afternoon" if has_afternoon else None
                elif has_morning and has_afternoon:
                    status_str = "All Day"
                elif has_morning:
                    status_str = "Morning Only"
                elif has_afternoon:
                    status_str = "Afternoon Only"

                if status_str:
                    available_dates.append({
                        "date": day.isoformat(),
                        "weekday": day.strftime("%A"),
                        "status": status_str
                    })

            if available_dates:
                break
            first_day = last_day + timedelta(days=1)
            last_day = first_day + timedelta(days=7)

        # 3. Response
        if not available_dates:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [f"I'm sorry, I couldn't find any {time_pref if time_pref != 'any' else ''} availability for the next 2 months."]}}]
                }
            }

        return {
            "fulfillmentResponse": {
                "messages": [] # Return EMPTY messages so the Playbook generates the text
            },
            "sessionInfo": {
                "parameters": {
                    "available_dates": available_dates
                }
            }
        }

    except Exception as e:
        logger.error(f"Error in find_available_dates: {describe_error(e)}")
        return {"fulfillmentResponse": {"messages": [{"text": {"text": ["Error checking dates."]}}]}}

async def get_slots_for_day(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Tool 2: Gets specific slots for a chosen day.
    """
    try:
        supabase = get_supabase()
        session_params = payload.get("sessionInfo", {}).get("parameters", {})
        
        target_date_str = session_params.get("date")
        if not target_date_str:
             return {"fulfillmentResponse": {"messages": [{"text": {"text": ["I need a specific date to check slots."]}}]}}
             
        # Normalize Date
        try:
            iso_str = parse_dialogflow_datetime(target_date_str)
            dt = datetime.fromisoformat(iso_str)
            target_date = CLINIC_TIMEZONE.localize(dt.replace(tzinfo=None))
        except:
             return {"fulfillmentResponse": {"messages": [{"text": {"text": ["Invalid date format."]}}]}}

        time_pref = (session_params.get("time_preference") or "any").lower()
        doctor_id_param = session_params.get("doctor_id")
        
        doctors = supabase.table("doctors").select("*").eq("status", "active").execute().data
        if doctor_id_param:
            doctors = [d for d in doctors if d['id'] == doctor_id_param]
            if not doctors:
                return {"fulfillmentResponse": {"messages": [{"text": {"text": [UNKNOWN_DOCTOR_MESSAGE]}}]}}

        found_slots = find_free_slots(supabase, target_date, doctors)
        if time_pref == "morning":
            found_slots = [s for s in found_slots if s["datetime"].hour < 12]
        elif time_pref == "afternoon":
            found_slots = [s for s in found_slots if s["datetime"].hour >= 12]

        # For a specific time, answer with that time or the closest ones. A whole
        # day for every doctor is a long list that the agent can misread.
        wanted = parse_clock_time(time_pref)
        summary = f"{len(found_slots)} slots found."
        if wanted and found_slots:
            found_slots = slots_near(found_slots, wanted)
            label = wanted.strftime("%I:%M %p")
            if found_slots[0]["datetime"].strftime("%I:%M %p") == label:
                summary = f"{label} is available with the doctors listed."
            else:
                summary = f"{label} is NOT available. The closest times are listed."

        # The doctor_id must stay: booking needs it, and without it the agent invents one
        final_slots = [
            {"time": s["time"], "doctor_name": s["doctor_name"], "doctor_id": s["doctor_id"]}
            for s in found_slots
        ]
        
        if not final_slots:
             return {"fulfillmentResponse": {"messages": [{"text": {"text": [f"No slots available on {target_date.strftime('%Y-%m-%d')}."]}}]}}

        return {
            "fulfillmentResponse": {
                "messages": [] # Return EMPTY messages so the Playbook generates the text
            },
            "sessionInfo": {
                "parameters": {
                    "daily_slots": final_slots,
                    "summary": summary
                }
            }
        }

    except Exception as e:
        logger.error(f"Error in get_slots_for_day: {describe_error(e)}")
        return {"fulfillmentResponse": {"messages": [{"text": {"text": ["Error fetching slots."]}}]}}
