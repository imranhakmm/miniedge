"""Redis pub/sub implementation of the MiniEdge bus contract."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel
from redis.asyncio import Redis

from miniedge.bus.abstract import AbstractBus, MessageT


class RedisBus(AbstractBus):
    """Redis-backed pub/sub bus for running services as separate processes."""

    def __init__(self, url: str = "redis://localhost:6379/0") -> None:
        self._redis: Redis = Redis.from_url(url, decode_responses=True)

    async def publish(self, topic: str, message: BaseModel) -> None:
        """Serialize a pydantic message as JSON and publish it to Redis."""
        payload = message.model_dump_json()
        await self._redis.publish(topic, payload)

    async def close(self) -> None:
        """Close the Redis connection pool during service shutdown."""
        await self._redis.aclose()

    async def _subscribe_generator(self, topic: str, model: type[MessageT]) -> AsyncIterator[MessageT]:
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(topic)
        try:
            async for raw_message in pubsub.listen():
                if not _is_payload_message(raw_message):
                    continue
                payload = raw_message["data"]
                if not isinstance(payload, str):
                    payload = payload.decode("utf-8")
                yield model.model_validate_json(payload)
        finally:
            await pubsub.unsubscribe(topic)
            await pubsub.close()

    def subscribe(self, topic: str, model: type[MessageT]) -> AsyncIterator[MessageT]:
        """Subscribe to Redis pub/sub messages and validate payloads."""
        return self._subscribe_generator(topic, model)


def _is_payload_message(raw_message: dict[str, Any]) -> bool:
    """Identify Redis pub/sub payload messages among subscribe control events."""
    return raw_message.get("type") == "message" and "data" in raw_message
