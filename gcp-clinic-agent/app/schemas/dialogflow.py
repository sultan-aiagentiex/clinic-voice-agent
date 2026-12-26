from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

class IntentInfo(BaseModel):
    lastMatchedIntent: str
    displayName: str

class PageInfo(BaseModel):
    currentPage: str
    displayName: str

class SessionInfo(BaseModel):
    session: str
    parameters: Dict[str, Any] = {}

class FulfillmentInfo(BaseModel):
    tag: str

class WebhookRequest(BaseModel):
    detectIntentResponseId: Optional[str] = None
    intentInfo: Optional[IntentInfo] = None
    pageInfo: Optional[PageInfo] = None
    sessionInfo: Optional[SessionInfo] = None
    fulfillmentInfo: Optional[FulfillmentInfo] = None
    text: Optional[str] = None
    languageCode: Optional[str] = None

class WebhookResponse(BaseModel):
    fulfillmentResponse: Dict[str, Any]
    sessionInfo: Optional[Dict[str, Any]] = None
    targetPage: Optional[str] = None
    targetFlow: Optional[str] = None
