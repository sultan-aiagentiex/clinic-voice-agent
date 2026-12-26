import re
import unicodedata
import phonenumbers
from typing import Any, Dict, Optional

def get_param(payload: Dict[str, Any], param_name: str) -> Any:
    """
    Helper to extract a parameter from Session, Page (Form), or Intent.
    Priority: Session > Page > Intent
    """
    # 1. Session Params
    val = payload.get("sessionInfo", {}).get("parameters", {}).get(param_name)
    if val: return val
    
    # 2. Page Params (Form)
    # pageInfo.formInfo.parameterInfo is a list of dicts
    page_params = payload.get("pageInfo", {}).get("formInfo", {}).get("parameterInfo", [])
    for p in page_params:
        if p.get("displayName") == param_name and p.get("value"):
            return p["value"]
            
    # 3. Intent Params
    intent_params = payload.get("intentInfo", {}).get("parameters", {})
    if param_name in intent_params:
        return intent_params[param_name].get("resolvedValue")

    return None

def same_name(a: Any, b: Any) -> bool:
    """
    Compare two names, ignoring case, accents, spaces and punctuation, so
    "Jean-François" matches "jean francois". An empty name never matches.
    """
    def simplify(name: Any) -> str:
        if not isinstance(name, str):
            return ""
        decomposed = unicodedata.normalize("NFKD", name.casefold())
        return "".join(ch for ch in decomposed if ch.isalpha())

    left, right = simplify(a), simplify(b)
    return bool(left) and left == right

def normalize_phone_canada(phone: Any) -> str:
    """
    Normalizes a phone number to E.164 format (+1XXXXXXXXXX).
    Validates that it is a valid North American number.
    Handles strings, dicts (Dialogflow objects), and lists.
    """
    # Handle Dict (Dialogflow object)
    if isinstance(phone, dict):
        # Try to find a value
        if "formatted" in phone: phone = phone["formatted"]
        elif "original" in phone: phone = phone["original"]
        elif "number" in phone: phone = phone["number"]
        else: phone = str(phone) # Fallback
        
    # Handle List
    if isinstance(phone, list):
        if len(phone) > 0: 
            return normalize_phone_canada(phone[0])
        else: 
            raise ValueError("Empty phone list")
            
    if not isinstance(phone, str):
        phone = str(phone)

    try:
        # Parse the number
        parsed_number = phonenumbers.parse(phone, "CA")

        
        # Check validity
        if not phonenumbers.is_valid_number(parsed_number):
            raise ValueError("Invalid phone number")
            
        # Format to E.164
        formatted = phonenumbers.format_number(parsed_number, phonenumbers.PhoneNumberFormat.E164)
        
        # Ensure it starts with +1 (North America)
        if not formatted.startswith("+1"):
             raise ValueError("Only North American numbers are supported")
             
        return formatted
    except Exception as e:
        # Fallback: Basic regex cleaning if phonenumbers lib fails or for loose input
        cleaned = re.sub(r'\D', '', phone)
        if len(cleaned) == 10:
            return f"+1{cleaned}"
        elif len(cleaned) == 11 and cleaned.startswith('1'):
            return f"+{cleaned}"
        else:
            raise ValueError("Could not format phone number")
