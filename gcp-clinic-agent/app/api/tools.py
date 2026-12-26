from datetime import date

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import List, Optional, Union, Dict, Any
from app.services import appointment_service, patient_service
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

# --- Request Models ---
# These models define the input schema for our tools.
# The LLM will use these to understand what arguments to pass.

def unwrap_typed_values(data: Any) -> Any:
    """
    Undo {"$string": "Marie"} and {"first_name": "Marie"}: the model sometimes
    wraps a value in its type or in the field's own name.

    Left wrapped, a patient is told their profile doesn't exist.
    """
    if not isinstance(data, dict):
        return data
    return {
        key: next(iter(value.values()))
        if isinstance(value, dict) and len(value) == 1
        and (next(iter(value)) == key or next(iter(value)).startswith("$"))
        else value
        for key, value in data.items()
    }


class ToolRequest(BaseModel):
    """Base for every tool request."""

    # Pydantic runs a subclass's "before" validators first, so those call
    # unwrap_typed_values themselves.
    @model_validator(mode="before")
    @classmethod
    def unwrap(cls, data: Any) -> Any:
        return unwrap_typed_values(data)


class FindAvailableDatesRequest(ToolRequest):
    start_date: Optional[str] = Field(None, description="Start date in YYYY-MM-DD format.")
    date_range: Optional[str] = Field("7", description="Number of days to scan.")
    time_preference: Optional[str] = Field("any", description="morning, afternoon, or any.")
    doctor_id: Optional[str] = Field(None, description="Optional doctor ID.")

    @model_validator(mode='before')
    @classmethod
    def normalize_dialogflow_dates(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            def extract_date(value):
                if isinstance(value, dict):
                    if 'year' in value and 'month' in value and 'day' in value:
                        return f"{int(value['year'])}-{int(value['month']):02d}-{int(value['day']):02d}"
                    if 'date_time' in value: return value['date_time']
                    if 'date' in value: return value['date']
                    if 'start_date' in value: return value['start_date']
                return value

            # For "the second week of January" the LLM sends {"start_date": ..., "end_date": ...}
            date_range = data.get('date_range')
            if isinstance(date_range, dict):
                start = extract_date(date_range.get('start_date') or data.get('start_date'))
                end = extract_date(date_range.get('end_date'))
                data['start_date'] = start
                try:
                    data['date_range'] = str((date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days)
                except (TypeError, ValueError):
                    data['date_range'] = "7"
            elif isinstance(date_range, (int, float)):
                data['date_range'] = str(int(date_range))

            if 'start_date' in data:
                 data['start_date'] = extract_date(data['start_date'])
        return data

class GetSlotsForDayRequest(ToolRequest):
    date: str = Field(..., description="The specific date to check (YYYY-MM-DD).")
    time_preference: Optional[str] = Field("any", description="morning, afternoon, any, or a specific time such as 15:00.")
    doctor_id: Optional[str] = Field(None, description="Optional doctor ID.")

    @model_validator(mode='before')
    @classmethod
    def normalize_dialogflow_dates(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            def extract_date(value):
                if isinstance(value, dict):
                    if 'year' in value and 'month' in value and 'day' in value:
                        return f"{int(value['year'])}-{int(value['month']):02d}-{int(value['day']):02d}"
                    if 'date_time' in value: return value['date_time']
                    if 'date' in value: return value['date']
                return value

            if 'date' in data:
                 data['date'] = extract_date(data['date'])
        return data

class BookAppointmentRequest(ToolRequest):
    patient_id: Optional[Union[str, Dict[str, Any]]] = Field(None, description="The ID of the patient. REQUIRED for booking.")
    phone_number: Optional[Union[str, Dict[str, Any]]] = Field(None, description="The patient's phone number (alternative to patient_id).")
    doctor_id: Optional[Union[str, Dict[str, Any]]] = Field(None, description="The ID of the doctor.")
    appointment_time: Union[str, Dict[str, Any]] = Field(..., description="ISO 8601 datetime string of the slot to book.")
    visit_reason: Optional[str] = Field(None, description="The reason for the visit.")
    is_emergency: bool = Field(False, description="Whether this is an emergency appointment.")

    @field_validator('is_emergency', mode='before')
    @classmethod
    def read_emergency_flag(cls, value):
        # The LLM may send true, "true", "yes" or null
        if isinstance(value, str):
            return value.strip().lower() in ("true", "yes", "1", "oui")
        return bool(value)

    @model_validator(mode='before')
    @classmethod
    def normalize_dialogflow_inputs(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            # Helper to extract date string from various nested structures
            def extract_date(value):
                if isinstance(value, dict):
                    # Handle Dialogflow Date Object
                    if 'year' in value and 'month' in value and 'day' in value:
                        date_str = f"{int(value['year'])}-{int(value['month']):02d}-{int(value['day']):02d}"
                        # If time is also present in the parent or sibling, we might need it, 
                        # but usually appointment_time comes as a full ISO string or a specific object.
                        # If this is just a date, we return it.
                        return date_str

                    if 'date_time' in value: return value['date_time']
                    if 'date' in value and 'time' in value:
                        # Handle {date: "...", time: "..."}
                        return f"{value['date']}T{value['time']}"
                    if 'date' in value: return value['date']
                    if 'appointment_time' in value: return value['appointment_time']
                return value
            
            # Helper to extract string from dict (Dialogflow param)
            def extract_str(value):
                if isinstance(value, dict):
                    if 'original' in value: return value['original']
                    if 'formatted' in value: return value['formatted']
                    # Fallback to first value if it's a simple dict
                    return str(value)
                return value

            # Fix for LLM nesting appointment_time
            if 'appointment_time' in data:
                 data['appointment_time'] = extract_date(data['appointment_time'])
            
            # Fix for LLM nesting patient_id
            if 'patient_id' in data:
                if isinstance(data['patient_id'], dict):
                    inner = data['patient_id']
                    if 'patient_id' in inner:
                        data['patient_id'] = inner['patient_id']
                    elif 'phone_number' in inner:
                        # LLM passed phone number in patient_id field
                        data['phone_number'] = inner['phone_number']
                        data['patient_id'] = None
            
            # Fix for LLM nesting doctor_id
            if 'doctor_id' in data and isinstance(data['doctor_id'], dict):
                 inner = data['doctor_id']
                 if 'doctor_id' in inner:
                     data['doctor_id'] = inner['doctor_id']
                     
            # Extract strings if they are still dicts
            if 'phone_number' in data: data['phone_number'] = extract_str(data['phone_number'])
            if 'patient_id' in data: data['patient_id'] = extract_str(data['patient_id'])
            if 'doctor_id' in data: data['doctor_id'] = extract_str(data['doctor_id'])
            
        return data

class CreatePatientRequest(ToolRequest):
    first_name: str = Field(..., description="Patient's first name.")
    last_name: str = Field(..., description="Patient's last name.")
    phone_number: Union[str, Dict[str, Any]] = Field(..., description="Patient's phone number.")

    @model_validator(mode='before')
    @classmethod
    def flatten_nested_params(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            if 'phone_number' in data:
                val = data['phone_number']
                if isinstance(val, dict):
                    if 'phone_number' in val:
                        data['phone_number'] = val['phone_number']
                    elif 'original' in val:
                        data['phone_number'] = val['original']
                    elif 'formatted' in val:
                        data['phone_number'] = val['formatted']
                    elif 'number' in val:
                        data['phone_number'] = val['number']
        return data

class SearchPatientRequest(ToolRequest):
    phone_number: Union[str, Dict[str, Any]] = Field(..., description="Patient's phone number to search.")
    first_name: Optional[str] = Field(None, description="Patient's first name, used to verify the caller.")
    last_name: Optional[str] = Field(None, description="Patient's last name, used to verify the caller.")

    @model_validator(mode='before')
    @classmethod
    def flatten_nested_params(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            # Fix for LLM nesting phone_number inside phone_number
            if 'phone_number' in data:
                val = data['phone_number']
                if isinstance(val, dict):
                    # Check for double nesting {phone_number: {phone_number: ...}}
                    if 'phone_number' in val:
                        data['phone_number'] = val['phone_number']
                    # Check for Dialogflow param object {original: "...", ...}
                    elif 'original' in val:
                        data['phone_number'] = val['original']
                    elif 'formatted' in val:
                        data['phone_number'] = val['formatted']
                    elif 'number' in val:
                        data['phone_number'] = val['number']
        return data

class SearchAppointmentRequest(ToolRequest):
    phone_number: Union[str, Dict[str, Any]] = Field(..., description="Patient's phone number to find appointments for.")
    first_name: Optional[str] = Field(None, description="Patient's first name, used to verify the caller.")
    last_name: Optional[str] = Field(None, description="Patient's last name, used to verify the caller.")

    @model_validator(mode='before')
    @classmethod
    def flatten_nested_params(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            if 'phone_number' in data:
                val = data['phone_number']
                if isinstance(val, dict):
                    if 'phone_number' in val:
                        data['phone_number'] = val['phone_number']
                    elif 'original' in val:
                        data['phone_number'] = val['original']
                    elif 'formatted' in val:
                        data['phone_number'] = val['formatted']
                    elif 'number' in val:
                        data['phone_number'] = val['number']
        return data

class CancelAppointmentRequest(ToolRequest):
    appointment_id: str = Field(..., description="The ID of the appointment to cancel.")
    phone_number: Optional[Union[str, Dict[str, Any]]] = Field(None, description="Patient's phone number, used to verify the caller.")
    first_name: Optional[str] = Field(None, description="Patient's first name, used to verify the caller.")
    last_name: Optional[str] = Field(None, description="Patient's last name, used to verify the caller.")

    @model_validator(mode='before')
    @classmethod
    def flatten_nested_params(cls, data):
        data = unwrap_typed_values(data)
        if isinstance(data, dict):
            # Fix for LLM nesting appointment_id inside appointment_id
            if 'appointment_id' in data and isinstance(data['appointment_id'], dict):
                 inner = data['appointment_id']
                 if 'appointment_id' in inner:
                     data['appointment_id'] = inner['appointment_id']
        return data

# --- Response Models ---
class FindAvailableDatesResponse(BaseModel):
    available_dates: List[Dict[str, str]] = Field(..., description="List of dates with status.")
    message: str

class GetSlotsForDayResponse(BaseModel):
    daily_slots: List[Dict[str, str]] = Field(..., description="List of slots for the day.")
    message: str

class BookingResponse(BaseModel):
    confirmation_code: Optional[str] = None
    doctor_name: Optional[str] = None
    status: str
    message: str

class PatientResponse(BaseModel):
    patient_id: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    last_doctor_name: Optional[str] = None
    last_doctor_id: Optional[str] = None
    message: str

class DoctorResponse(BaseModel):
    doctor_id: Optional[str] = None
    doctor_name: Optional[str] = None
    message: str

class SearchDoctorRequest(ToolRequest):
    doctor_name: str = Field(..., description="The name of the doctor to search for.")

# --- Endpoints ---

@router.post("/book-appointment", response_model=BookingResponse)
async def book_appointment(request: BookAppointmentRequest, response: Response):
    """
    Books an appointment for a patient.

    Returns 200 only when the appointment is actually written. On any failure
    (bad time, missing profile, DB error) it returns 422 with status "failed" so
    the agent recovers deliberately instead of treating the call as booked.
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "patient_id": request.patient_id,
                "phone_number": request.phone_number,
                "doctor_id": request.doctor_id,
                "appointment_time": request.appointment_time,
                "visit_reason": request.visit_reason,
                "is_emergency": request.is_emergency
            }
        }
    }
    result = await appointment_service.book_appointment(payload)

    # Extract message
    try:
        msg = result["fulfillmentResponse"]["messages"][0]["text"]["text"][0]
    except (KeyError, IndexError):
        msg = "Booking processed."

    # The service marks a real write with booking_status == "confirmed".
    params = result.get("sessionInfo", {}).get("parameters", {})
    if params.get("booking_status") == "confirmed":
        return BookingResponse(
            confirmation_code=params.get("confirmation_code"),
            doctor_name=params.get("doctor_name"),
            status="confirmed",
            message=msg,
        )

    # Failed write: do NOT return 200.
    response.status_code = 422
    return BookingResponse(confirmation_code=None, status="failed", message=msg)

@router.post("/create-patient", response_model=PatientResponse)
async def create_patient(request: CreatePatientRequest):
    """
    Creates a new patient profile.
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "first_name": request.first_name,
                "last_name": request.last_name,
                "phone_number": request.phone_number
            }
        }
    }
    result = await patient_service.create_patient(payload)
    
    try:
        msg = result["fulfillmentResponse"]["messages"][0]["text"]["text"][0]
    except (KeyError, IndexError):
        msg = "Processed."

    patient_id = result.get("sessionInfo", {}).get("parameters", {}).get("patient_id")
    
    return PatientResponse(
        patient_id=patient_id,
        first_name=request.first_name,
        last_name=request.last_name,
        message=msg
    )

@router.post("/search-patient", response_model=PatientResponse)
async def search_patient(request: SearchPatientRequest):
    """
    Finds an existing patient by phone number and full name.
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "phone_number": request.phone_number,
                "first_name": request.first_name,
                "last_name": request.last_name
            }
        }
    }
    result = await patient_service.search_client(payload)
    
    try:
        msg = result["fulfillmentResponse"]["messages"][0]["text"]["text"][0]
    except (KeyError, IndexError):
        msg = "Processed."

    params = result.get("sessionInfo", {}).get("parameters", {})
    patient_id = params.get("patient_id")
    first_name = params.get("first_name")
    last_name = params.get("last_name")
    last_doctor_name = params.get("last_doctor_name")
    last_doctor_id = params.get("last_doctor_id")
    
    return PatientResponse(
        patient_id=patient_id,
        first_name=first_name,
        last_name=last_name,
        last_doctor_name=last_doctor_name,
        last_doctor_id=last_doctor_id,
        message=msg
    )

@router.post("/search-appointment")
async def search_appointment(request: SearchAppointmentRequest):
    """
    Finds upcoming appointments for a patient, by phone number and full name.
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "phone_number": request.phone_number,
                "first_name": request.first_name,
                "last_name": request.last_name
            }
        }
    }
    return await appointment_service.search_appointment(payload)

@router.post("/cancel-appointment")
async def cancel_appointment(request: CancelAppointmentRequest):
    """
    Cancels an appointment that belongs to the verified patient.
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "appointment_id": request.appointment_id,
                "phone_number": request.phone_number,
                "first_name": request.first_name,
                "last_name": request.last_name
            }
        }
    }
    return await appointment_service.cancel_appointment(payload)

@router.post("/search-doctor", response_model=DoctorResponse)
async def search_doctor(request: SearchDoctorRequest):
    """
    Searches for a doctor by name.
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "doctor_name": request.doctor_name
            }
        }
    }
    result = await appointment_service.search_doctor(payload)
    
    try:
        msg = result["fulfillmentResponse"]["messages"][0]["text"]["text"][0]
    except (KeyError, IndexError):
        msg = "Processed."

    params = result.get("sessionInfo", {}).get("parameters", {})
    doctor_id = params.get("doctor_id")
    doctor_name = params.get("doctor_name")
    
    return DoctorResponse(
        doctor_id=doctor_id,
        doctor_name=doctor_name,
        message=msg
    )

@router.post("/find-available-dates", response_model=FindAvailableDatesResponse)
async def find_available_dates(request: FindAvailableDatesRequest):
    """
    Dialogflow Tool: Find Available Dates
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "start_date": request.start_date,
                "date_range": request.date_range,
                "time_preference": request.time_preference,
                "doctor_id": request.doctor_id
            }
        }
    }
    result = await appointment_service.find_available_dates(payload)
    
    dates = result.get("sessionInfo", {}).get("parameters", {}).get("available_dates", [])
    found = f"{len(dates)} dates found." if dates else "No dates found."
    try:
        msg = result["fulfillmentResponse"]["messages"][0]["text"]["text"][0]
    except:
        msg = found
        
    return FindAvailableDatesResponse(available_dates=dates, message=msg)

@router.post("/get-slots-for-day", response_model=GetSlotsForDayResponse)
async def get_slots_for_day(request: GetSlotsForDayRequest):
    """
    Dialogflow Tool: Get Slots For Day
    """
    payload = {
        "sessionInfo": {
            "parameters": {
                "date": request.date,
                "time_preference": request.time_preference,
                "doctor_id": request.doctor_id
            }
        }
    }
    result = await appointment_service.get_slots_for_day(payload)
    
    params = result.get("sessionInfo", {}).get("parameters", {})
    slots = params.get("daily_slots", [])
    try:
        msg = result["fulfillmentResponse"]["messages"][0]["text"]["text"][0]
    except:
        msg = params.get("summary", "No slots found.")
        
    return GetSlotsForDayResponse(daily_slots=slots, message=msg)
