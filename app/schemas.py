import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import Channel, DeliveryStatus, Priority


class NotificationCreate(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    channels: list[Channel] = Field(min_length=1)
    priority: Priority = Priority.normal
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, min_length=1)
    template_id: uuid.UUID | None = None
    variables: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_content(self) -> "NotificationCreate":
        if bool(self.body) == bool(self.template_id):
            raise ValueError("Provide exactly one of body or template_id")
        if len(set(self.channels)) != len(self.channels):
            raise ValueError("channels must not contain duplicates")
        return self


class DeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    channel: Channel
    status: DeliveryStatus
    attempts: int
    provider_message_id: str | None
    last_error: str | None
    sent_at: datetime | None
    delivered_at: datetime | None


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: str
    priority: Priority
    status: DeliveryStatus
    subject: str | None
    body: str
    template_id: uuid.UUID | None
    variables: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    deliveries: list[DeliveryResponse]


class PreferenceUpdate(BaseModel):
    channels: dict[Channel, bool] = Field(min_length=1)


class PreferenceResponse(BaseModel):
    user_id: str
    channels: dict[Channel, bool]


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    subject: str | None = Field(default=None, max_length=255)
    body: str = Field(min_length=1)


class TemplateResponse(TemplateCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
