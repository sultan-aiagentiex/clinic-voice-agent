from typing import Dict, Any
from app.db.supabase_client import get_supabase
from app.core.logging import describe_error
from app.services.utils import normalize_phone_canada, get_param, same_name
import logging

logger = logging.getLogger(__name__)

# One answer for "no such number" and "wrong name", so a caller can't use the
# agent to find out who is a patient here.
NOT_VERIFIED_MESSAGE = "I couldn't find a profile matching that name and phone number."


def find_verified_patients(supabase, raw_phone: Any, first_name: Any, last_name: Any) -> list:
    """
    Return the patients whose phone number AND full name both match.

    Every lookup, cancellation and registration goes through this check: a phone
    number alone is easy to know, so it never identifies a caller by itself.
    Several patients may share a phone (families), so the name also picks the
    right one. Raises ValueError if the phone number is not usable.
    """
    phone = normalize_phone_canada(raw_phone)
    # Search both E.164 (+1...) and raw 10-digit formats, as older rows vary
    variants = [phone, phone[2:]] if phone.startswith("+1") else [phone]
    res = supabase.table("patients").select("*").in_("phone", variants).execute()
    return [
        p for p in res.data or []
        if same_name(p.get("first_name"), first_name) and same_name(p.get("last_name"), last_name)
    ]

async def create_patient(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Creates a new patient record.
    Expects 'first_name', 'last_name', and 'phone_number' in session parameters.
    """
    try:
        supabase = get_supabase()
        session_params = payload.get("sessionInfo", {}).get("parameters", {})
        
        first_name = get_param(payload, "first_name") or session_params.get("name", {}).get("given-name")
        last_name = get_param(payload, "last_name") or session_params.get("name", {}).get("last-name")
        raw_phone = get_param(payload, "phone_number")


        # Fallback for name if passed as a single string
        if not first_name and session_params.get("name"):
             parts = session_params.get("name").split(" ")
             first_name = parts[0]
             last_name = " ".join(parts[1:]) if len(parts) > 1 else ""

        if not first_name or not raw_phone:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need your name and phone number to create a profile."]}}]
                }
            }

        # Normalize Phone
        try:
            phone = normalize_phone_canada(raw_phone)
        except ValueError:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["The phone number provided doesn't look valid. Could you say it again?"]}}]
                }
            }

        # Reuse a profile only when the name matches too. Someone else on the same
        # phone gets a profile of their own instead of this one.
        existing = find_verified_patients(supabase, phone, first_name, last_name)
        if existing:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I found an existing profile with that number. Welcome back."]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "patient_id": existing[0]['id'],
                        "first_name": first_name # Update session with known name
                    }
                }
            }

        # Create new patient
        new_patient = {
            "first_name": first_name,
            "last_name": last_name or "", # Handle optional last name
            "phone": phone,
            "created_at": "now()"
        }
        
        res = supabase.table("patients").insert(new_patient).execute()
        
        if res.data:
            patient_id = res.data[0]['id']
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [f"Thanks {first_name}, I've created your profile."]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "patient_id": patient_id
                    }
                }
            }
        else:
            raise Exception("Failed to insert patient")

    except Exception as e:
        logger.error(f"Error in create_patient: {describe_error(e)}")
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I'm having trouble creating your profile right now."]}}]
            }
        }

async def search_client(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Finds the caller's own profile. Needs the phone number and the full name.
    """
    try:
        supabase = get_supabase()
        raw_phone = get_param(payload, "phone_number")
        
        if not raw_phone:
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need a phone number to look up your account."]}}]
                }
            }

        first_name = get_param(payload, "first_name")
        last_name = get_param(payload, "last_name")
        if not first_name or not last_name:
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I need your first and last name to look up your account."]}}]
                }
            }

        try:
            phone = normalize_phone_canada(raw_phone)
            matches = find_verified_patients(supabase, phone, first_name, last_name)
        except ValueError:
             # Log the failure server-side; never echo raw input back to the caller.
             logger.error(f"Phone normalization failed in search_client")
             return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["That phone number doesn't look right. Can you repeat it?"]}}]
                }
            }

        if matches:
            patient = matches[0]
            first_name = patient.get('first_name', 'there')
            patient_id = patient['id']

            # Fetch Last Doctor
            last_doctor_name = None
            last_doctor_id = None
            
            try:
                # Get most recent appointment regardless of status
                appt_res = supabase.table("appointments")\
                    .select("doctor_id")\
                    .eq("patient_id", patient_id)\
                    .order("appointment_datetime", desc=True)\
                    .limit(1)\
                    .execute()
                
                if appt_res.data:
                    last_doctor_id = appt_res.data[0]['doctor_id']
                    
                    # Get Doctor Name
                    doc_res = supabase.table("doctors").select("last_name").eq("id", last_doctor_id).execute()
                    if doc_res.data:
                        last_doctor_name = f"Dr. {doc_res.data[0]['last_name']}"
            except Exception as e:
                logger.warning(f"Could not fetch last doctor: {describe_error(e)}")

            return {
                "fulfillmentResponse": {
                    # We don't say much here, we let the Triage page handle the greeting
                    "messages": [{"text": {"text": [f"Thanks, {first_name}."]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "patient_id": patient_id,
                        "first_name": first_name,
                        "last_name": patient['last_name'],
                        "phone_number": phone, # Store normalized number
                        "last_doctor_id": last_doctor_id,
                        "last_doctor_name": last_doctor_name,
                        "status": "existing_patient" # Signal for routing
                    }
                }
            }
        else:
            # Not found -> Trigger transition to New Patient Flow
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": [NOT_VERIFIED_MESSAGE]}}]
                },
                "sessionInfo": {
                    "parameters": {
                        "status": "new_patient"
                    }
                }
            }

    except Exception as e:
        logger.error(f"Error in search_client: {describe_error(e)}")
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I'm having trouble accessing the database right now."]}}]
            }
        }
