"""In-process asyncio bus for deterministic local runs and tests."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import suppress

from pydantic import BaseModel

from miniedge.bus.abstract import AbstractBus, MessageT


class InProcessBus(AbstractBus):
    """Fan-out pub/sub transport backed by asyncio queues in one Python process."""

    def __init__(self, queue_maxsize: int = 1_000) -> None:
        self._queue_maxsize = queue_maxsize
        self._subscribers: defaultdict[str, set[asyncio.Queue[BaseModel]]] = defaultdict(set)
        self._closed = False

    async def publish(self, topic: str, message: BaseModel) -> None:
        """Publish a message to all current subscribers without blocking hot paths."""
        if self._closed:
            raise RuntimeError("bus is closed")
        queues = tuple(self._subscribers.get(topic, ()))
        for queue in queues:
            await queue.put(message)

    async def close(self) -> None:
        """Close the bus and unblock waiting subscribers with sentinels."""
        self._closed = True
        for queues in self._subscribers.values():
            for queue in tuple(queues):
                with suppress(asyncio.QueueFull):
                    queue.put_nowait(_ClosedMessage())
        self._subscribers.clear()

    async def _subscribe_generator(
        self, topic: str, model: type[MessageT], queue: asyncio.Queue[BaseModel]
    ) -> AsyncIterator[MessageT]:
        try:
            while True:
                payload = await queue.get()
                if isinstance(payload, _ClosedMessage):
                    break
                if isinstance(payload, model):
                    yield payload
                else:
                    yield model.model_validate(payload.model_dump(mode="json"))
        finally:
            self._subscribers[topic].discard(queue)

    def subscribe(self, topic: str, model: type[MessageT]) -> AsyncIterator[MessageT]:
        """Subscribe to messages published after subscription registration."""
        if self._closed:
            raise RuntimeError("bus is closed")
        queue: asyncio.Queue[BaseModel] = asyncio.Queue(maxsize=self._queue_maxsize)
        self._subscribers[topic].add(queue)
        return self._subscribe_generator(topic, model, queue)


class _ClosedMessage(BaseModel):
    """Internal sentinel used to wake subscribers during shutdown."""
