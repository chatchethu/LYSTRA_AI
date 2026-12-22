from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, Field, AliasChoices, model_validator
from typing import Optional, List, Any, Dict

class MessageBase(BaseModel):
    role: str
    content: str
    tool_calls: Optional[List[Any]] = None
    tool_results: Optional[List[Any]] = None
    intent: Optional[str] = None
    model_used: Optional[str] = None
    tokens_prompt: Optional[int] = None
    tokens_completion: Optional[int] = None
    duration_ms: Optional[int] = None
    blocks: Optional[List[Dict[str, Any]]] = None
    request_id: Optional[str] = None
    task_id: Optional[UUID] = None
    metadata_: dict = Field(default_factory=dict, validation_alias=AliasChoices("metadata_", "metadata"), serialization_alias="metadata")

    
    model_config = {"protected_namespaces": ()}

class MessageCreate(MessageBase):
    conversation_id: UUID
    user_id: UUID

class MessageResponse(MessageBase):
    id: UUID
    conversation_id: UUID
    user_id: UUID
    created_at: datetime
    
    model_config = {"from_attributes": True, "populate_by_name": True}

class MessageAttachment(BaseModel):
    file_id: str
    filename: str
    file_type: str = "document"
    file_url: str


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=30000)
    conversation_id: Optional[UUID] = None
    file_id: Optional[UUID] = None
    file_ids: Optional[List[UUID]] = None
    attachments: Optional[List[MessageAttachment]] = None
    user_location: Optional[str] = Field(default=None, max_length=200)
    user_timezone: Optional[str] = Field(default=None, max_length=64)
    style_modifier: Optional[str] = Field(default=None, max_length=500)
    polish_english_only: bool = False

    @model_validator(mode="after")
    def validate_message_or_attachment(self) -> "ChatRequest":
        self.message = (self.message or "").strip()
        has_file = bool(self.file_id or self.file_ids or self.attachments)
        if not self.message and not has_file:
            raise ValueError("Message text or file attachment is required.")
        return self

class ChatResponse(BaseModel):
    message: MessageResponse
    conversation_id: UUID

class StreamChunk(BaseModel):
    chunk: str
    is_done: bool
