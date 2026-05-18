"""Tests for the in-process async bus."""

import asyncio

import pytest

from miniedge.bus import InProcessBus
from miniedge.schemas import MarketTick


@pytest.mark.asyncio
async def test_inprocess_bus_delivers_to_subscriber() -> None:
    """A subscriber receives messages published after subscription."""
    bus = InProcessBus()
    subscription = bus.subscribe("market.ticks", MarketTick)
    tick = MarketTick(ticker="ABC", bid=10.0, ask=10.2, currency="USD")

    await bus.publish("market.ticks", tick)
    received = await asyncio.wait_for(anext(subscription), timeout=1.0)
    await bus.close()

    assert received == tick


@pytest.mark.asyncio
async def test_inprocess_bus_fans_out_to_multiple_subscribers() -> None:
    """The local bus mirrors Redis pub/sub fan-out semantics."""
    bus = InProcessBus()
    first = bus.subscribe("market.ticks", MarketTick)
    second = bus.subscribe("market.ticks", MarketTick)
    tick = MarketTick(ticker="XYZ", bid=20.0, ask=20.2, currency="USD")

    await bus.publish("market.ticks", tick)
    first_received = await asyncio.wait_for(anext(first), timeout=1.0)
    second_received = await asyncio.wait_for(anext(second), timeout=1.0)
    await bus.close()

    assert first_received == tick
    assert second_received == tick


@pytest.mark.asyncio
async def test_inprocess_bus_rejects_publish_after_close() -> None:
    """Closed buses fail loudly instead of silently dropping trading messages."""
    bus = InProcessBus()
    await bus.close()

    with pytest.raises(RuntimeError, match="bus is closed"):
        await bus.publish("market.ticks", MarketTick(ticker="ABC", bid=1.0, ask=1.1, currency="USD"))
