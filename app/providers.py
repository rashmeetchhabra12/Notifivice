import random
import uuid
from dataclasses import dataclass

from app.config import settings
from app.models import Channel, Notification


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProviderResult:
    message_id: str
    delivered: bool = True


class MockProvider:
    def __init__(self, channel: Channel) -> None:
        self.channel = channel

    def send(self, notification: Notification) -> ProviderResult:
        if random.random() < settings.provider_failure_rate:
            raise ProviderError(f"Mock {self.channel.value} provider failure")
        return ProviderResult(message_id=f"mock-{self.channel.value}-{uuid.uuid4()}")


providers = {channel: MockProvider(channel) for channel in Channel}
