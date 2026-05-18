"""Abstract pub/sub bus contract shared by Redis and in-process implementations."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel

MessageT = TypeVar("MessageT", bound=BaseModel)


class AbstractBus(ABC):
    """Async pub/sub transport for ticks, quotes, trades, and risk messages."""

    @abstractmethod
    async def publish(self, topic: str, message: BaseModel) -> None:
        """Publish a pydantic message to a topic."""

    @abstractmethod
    def subscribe(self, topic: str, model: type[MessageT]) -> AsyncIterator[MessageT]:
        """Subscribe to a topic and validate each payload as `model`."""

    @abstractmethod
    async def close(self) -> None:
        """Release bus resources during graceful service shutdown."""
