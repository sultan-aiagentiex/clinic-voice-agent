import logging

from fastapi import APIRouter, Request

from app.core.logging import describe_error
from app.services import appointment_service, patient_service

router = APIRouter()
logger = logging.getLogger(__name__)

@router.post("")
async def handle_webhook(request: Request):
    """
    Main entry point for Dialogflow CX Webhooks.
    """
    try:
        payload = await request.json()
        tag = payload.get("fulfillmentInfo", {}).get("tag")
        
        logger.info(f"Received webhook with tag: {tag}")

        if tag == "book_appointment":
            return await appointment_service.book_appointment(payload)
            
        elif tag == "create_client":
            return await patient_service.create_patient(payload)
            
        elif tag == "search_client":
            return await patient_service.search_client(payload)

        elif tag == "search_appointment":
            return await appointment_service.search_appointment(payload)
            
        elif tag == "cancel_appointment":
            return await appointment_service.cancel_appointment(payload)
            
        else:
            logger.warning(f"Unknown tag: {tag}")
            return {
                "fulfillmentResponse": {
                    "messages": [{"text": {"text": ["I'm sorry, I didn't understand that request."]}}]
                }
            }

    except Exception as e:
        logger.error(f"Error processing webhook: {describe_error(e)}")
        # Return a safe error message to the voice agent
        return {
            "fulfillmentResponse": {
                "messages": [{"text": {"text": ["I'm having trouble accessing the system right now. Please try again later."]}}]
            }
        }
