---
related_files:
  - ../../gcp-clinic-agent/app/services/utils.py
  - ../../gcp-clinic-agent/app/services/patient_service.py
constants:
  TARGET_FORMAT: E.164
  COUNTRY_CODE: "+1"
  REGION: CA
---

# Phone Number Normalization

This document describes how the system normalizes phone numbers to E.164 format for consistent storage and lookup.

## Target Format: E.164

All phone numbers are normalized to **E.164 international format**:

```
+1XXXXXXXXXX
```

Where:
- `+1` = North American country code
- `XXXXXXXXXX` = 10-digit phone number (area code + local number)

## Input Formats Handled

The system accepts phone numbers in many formats:

| Input | Normalized Output |
|-------|-------------------|
| `4165550123` | `+14165550123` |
| `(416) 555-0123` | `+14165550123` |
| `416-555-0123` | `+14165550123` |
| `416.555.0123` | `+14165550123` |
| `416 555 0123` | `+14165550123` |
| `1-416-555-0123` | `+14165550123` |
| `+1-416-555-0123` | `+14165550123` |
| `+14165550123` | `+14165550123` |
| `14165550123` | `+14165550123` |

## Implementation

**File**: `gcp-clinic-agent/app/services/utils.py`
**Function**: `normalize_phone_canada(phone: Any) -> str`

### Full Implementation

```python
import phonenumbers
import re
from typing import Any

def normalize_phone_canada(phone: Any) -> str:
    """
    Normalize phone number to E.164 format (+1XXXXXXXXXX).

    Args:
        phone: Phone number in various formats (str, dict, list)

    Returns:
        Normalized phone number string

    Raises:
        ValueError: If phone cannot be normalized
    """
    # Handle Dialogflow parameter objects
    if isinstance(phone, dict):
        # Extract from {original: "...", formatted: "...", ...}
        phone = phone.get('original') or phone.get('formatted') or str(phone)

    if isinstance(phone, list):
        phone = phone[0] if phone else ""

    phone_str = str(phone).strip()

    if not phone_str:
        raise ValueError("Empty phone number")

    try:
        # Parse as Canadian number
        parsed = phonenumbers.parse(phone_str, "CA")

        # Validate
        if not phonenumbers.is_valid_number(parsed):
            raise ValueError(f"Invalid phone number: {phone_str}")

        # Format to E.164
        return phonenumbers.format_number(
            parsed,
            phonenumbers.PhoneNumberFormat.E164
        )

    except phonenumbers.NumberParseException:
        # Fallback: manual cleaning
        return _fallback_normalize(phone_str)


def _fallback_normalize(phone_str: str) -> str:
    """
    Fallback normalization using regex when phonenumbers library fails.
    """
    # Remove all non-digit characters
    digits = re.sub(r'\D', '', phone_str)

    # Handle different lengths
    if len(digits) == 10:
        # 10 digits: assume Canadian, add +1
        return f"+1{digits}"

    elif len(digits) == 11 and digits.startswith('1'):
        # 11 digits starting with 1: add +
        return f"+{digits}"

    elif len(digits) == 11 and not digits.startswith('1'):
        raise ValueError(f"Invalid 11-digit number: {phone_str}")

    else:
        raise ValueError(f"Cannot normalize phone: {phone_str} ({len(digits)} digits)")
```

## Dialogflow Input Handling

Dialogflow may pass phone numbers in various structures:

### String Format
```json
{
  "phone_number": "416-555-0123"
}
```

### Object Format (sys.phone-number entity)
```json
{
  "phone_number": {
    "original": "416-555-0123",
    "formatted": "+1 416-555-0123",
    "country_code": 1,
    "national_number": 4165550123
  }
}
```

### List Format
```json
{
  "phone_number": ["416-555-0123"]
}
```

The `normalize_phone_canada()` function handles all these cases.

## Database Search Strategy

Because phone formats might be inconsistent in the database, searches try multiple formats:

```python
def search_patient_by_phone(phone_raw):
    # Normalize the search input
    phone_normalized = normalize_phone_canada(phone_raw)

    # Try E.164 format first
    result = supabase.table("patients")\
        .select("*")\
        .eq("phone", phone_normalized)\
        .execute()

    if result.data:
        return result.data[0]

    # Fallback: try 10-digit format (in case DB has inconsistent data)
    phone_10_digit = phone_normalized[-10:]  # Last 10 digits
    result = supabase.table("patients")\
        .select("*")\
        .eq("phone", phone_10_digit)\
        .execute()

    if result.data:
        return result.data[0]

    return None
```

## Validation Rules

### Valid Numbers
- Must be 10 digits (after removing formatting)
- Or 11 digits starting with `1`
- Must be valid North American number

### Invalid Numbers
- Less than 10 digits
- More than 11 digits
- 11 digits not starting with `1`
- Non-North American country codes

### Examples

| Input | Valid | Reason |
|-------|-------|--------|
| `4165550123` | Yes | 10 digits |
| `14165550123` | Yes | 11 digits, starts with 1 |
| `5550123` | No | Only 7 digits |
| `441onal234567890` | No | UK number, not North American |
| `12345678901234` | No | Too many digits |

## Voice Input Considerations

When users speak phone numbers, Dialogflow may transcribe them in various ways:

| User Says | Transcription | Normalized |
|-----------|---------------|------------|
| "four one six five five five zero one two three" | "4165550123" | +14165550123 |
| "416-555-0123" | "416-555-0123" | +14165550123 |
| "four sixteen five five five oh one twenty three" | "4165550123" | +14165550123 |

The playbook instructs users to say numbers digit-by-digit for clarity:
> "Please say your phone number one digit at a time, starting with the area code."

## Storage Best Practices

1. **Always normalize before storage**:
   ```python
   patient_data = {
       "phone": normalize_phone_canada(raw_phone),
       ...
   }
   ```

2. **Index on normalized phone**:
   ```sql
   CREATE UNIQUE INDEX patients_phone_idx ON patients(phone);
   ```

3. **Validate on input**:
   ```python
   try:
       phone = normalize_phone_canada(user_input)
   except ValueError as e:
       return error_response("Invalid phone number")
   ```

## Error Messages

| Error | User Message |
|-------|--------------|
| Empty phone | "I need a phone number to continue." |
| Invalid format | "I couldn't understand that phone number. Please try again." |
| Too short | "That phone number seems incomplete. Please include the area code." |
| Too long | "That phone number has too many digits. Please try again." |

## Testing Phone Normalization

```python
# Test cases
test_cases = [
    ("4165550123", "+14165550123"),
    ("(416) 555-0123", "+14165550123"),
    ("416-555-0123", "+14165550123"),
    ("1-416-555-0123", "+14165550123"),
    ("+14165550123", "+14165550123"),
    ("416.555.0123", "+14165550123"),
    ({"original": "416-555-0123"}, "+14165550123"),
    (["416-555-0123"], "+14165550123"),
]

for input_val, expected in test_cases:
    result = normalize_phone_canada(input_val)
    assert result == expected, f"Failed: {input_val} → {result}"
```

## Quick Reference

| Task | Code |
|------|------|
| Normalize phone | `normalize_phone_canada(raw_phone)` |
| Get last 10 digits | `phone[-10:]` |
| Validate is E.164 | `phone.startswith('+1') and len(phone) == 12` |
| Format for display | `f"{phone[2:5]}-{phone[5:8]}-{phone[8:]}"` → "416-555-0123" |
