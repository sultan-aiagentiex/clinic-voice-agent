import logging
import re
from app.core.config import settings

# Regex patterns for PII. The digit guards keep IDs and timestamps readable.
PHONE_REGEX = r'(?<!\d)(?:\+?1[\s.-]?)?\(?[2-9]\d{2}\)?[\s.-]*\d{3}[\s.-]*\d{4}(?!\d)'
EMAIL_REGEX = r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+'
OHIP_REGEX = r'\b\d{4}[\s-]?\d{3}[\s-]?\d{3}[\s-]?[A-Za-z]{2}\b' # Basic Ontario Health Card pattern

class PIIRedactingFormatter(logging.Formatter):
    """
    Formatter that masks phone numbers, emails and health card numbers.

    This is a safety net. Names and transcripts have no pattern to match, so the
    code must not log them in the first place.
    """
    def format(self, record: logging.LogRecord) -> str:
        original_message = super().format(record)
        return self.redact(original_message)

    def redact(self, message: str) -> str:
        # Health cards first: their digits also look like a phone number
        message = re.sub(OHIP_REGEX, '[OHIP_REDACTED]', message)
        message = re.sub(EMAIL_REGEX, '[EMAIL_REDACTED]', message)
        message = re.sub(PHONE_REGEX, '[PHONE_REDACTED]', message)
        return message

def describe_error(error: Exception) -> str:
    """
    Describe an error for the logs without the patient's data.

    A database error's `details` can contain the whole rejected row, names
    included, so only its code and message are kept.
    """
    name = type(error).__name__
    code = getattr(error, "code", None)
    if code:
        return f"{name} {code}: {getattr(error, 'message', '')}"
    return f"{name}: {error}"

def configure_logging():
    """
    Configures the root logger to use the PII redacting formatter.
    """
    logger = logging.getLogger()
    logger.setLevel(settings.LOG_LEVEL)

    # Clear existing handlers
    if logger.handlers:
        logger.handlers = []

    handler = logging.StreamHandler()
    formatter = PIIRedactingFormatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    # These log full request URLs, which contain the values we search for
    for noisy in ("httpx", "httpcore", "hpack"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # If running in GCP, we might want to use google-cloud-logging
    # But for Cloud Run, writing JSON to stdout is usually sufficient and preferred
    # We can enhance this to output structured JSON later
