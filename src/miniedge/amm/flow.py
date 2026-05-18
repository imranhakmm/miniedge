"""Deterministic synthetic venue flow agents."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from miniedge.common.latency import stamp_emitted
from miniedge.schemas import Order, OrderType, Quote, Settings, Side, TimeInForce


@dataclass(frozen=True)
class FlowDecision:
    """One generated flow order and the agent family that produced it."""

    order: Order
    agent_family: str


class SyntheticFlowGenerator:
    """Noise and informed order-flow generator for the venue."""

    def __init__(self, settings: Settings, *, seed: int) -> None:
        self._settings = settings
        self._rng = np.random.default_rng(seed + 10_000)
        self._sequence = 0

    def generate(
        self,
        *,
        step: int,
        quotes: dict[str, Quote],
        market_factors: tuple[float, ...],
        ts: datetime,
        include_noise: bool = True,
        include_informed: bool = True,
    ) -> tuple[FlowDecision, ...]:
        """Generate deterministic noise and informed orders for one simulation step."""
        decisions: list[FlowDecision] = []
        symbols = sorted(quotes)
        if not symbols:
            return ()
        if include_noise and self._draw_probability(self._settings.amm.noise_order_probability):
            symbol = symbols[self._random_int(0, len(symbols) - 1)]
            quote = quotes[symbol]
            side = Side.BUY if self._draw_probability(0.5) else Side.SELL
            order_type = (
                OrderType.MARKET
                if self._draw_probability(self._settings.amm.noise_market_order_ratio)
                else OrderType.LIMIT
            )
            decisions.append(
                FlowDecision(
                    order=self._make_flow_order(
                        quote=quote,
                        side=side,
                        order_type=order_type,
                        ts=ts,
                        agent_id="NOISE",
                        price=_aggressive_limit_price(quote, side) if order_type is OrderType.LIMIT else None,
                    ),
                    agent_family="NOISE",
                )
            )
        if include_informed and self._draw_probability(self._settings.amm.informed_order_probability):
            move = self._lookahead_move(step, market_factors)
            threshold = self._settings.amm.informed_move_threshold_bps / 10_000.0
            if abs(move) > threshold:
                side = Side.BUY if move > 0.0 else Side.SELL
                symbol = symbols[self._random_int(0, len(symbols) - 1)]
                quote = quotes[symbol]
                decisions.append(
                    FlowDecision(
                        order=self._make_flow_order(
                            quote=quote,
                            side=side,
                            order_type=OrderType.MARKET,
                            ts=ts,
                            agent_id="INFORMED",
                            price=None,
                        ),
                        agent_family="INFORMED",
                    )
                )
        return tuple(decisions)

    def _make_flow_order(
        self,
        *,
        quote: Quote,
        side: Side,
        order_type: OrderType,
        ts: datetime,
        agent_id: str,
        price: float | None,
    ) -> Order:
        self._sequence += 1
        quantity = self._random_int(
            self._settings.amm.flow_min_size,
            self._settings.amm.flow_max_size,
        )
        client_order_id = f"{agent_id}-{quote.etf}-{self._sequence:08d}"
        return Order(
            client_order_id=client_order_id,
            etf=quote.etf,
            side=side,
            price=price,
            quantity=quantity,
            order_type=order_type,
            tif=TimeInForce.IOC if order_type is OrderType.MARKET else TimeInForce.DAY,
            agent_id=agent_id,
            is_desk=False,
            ts=ts,
            correlation_id=f"cid-flow-{client_order_id}",
            latency=(stamp_emitted(f"flow.{agent_id.lower()}", at=ts),),
        )

    def _lookahead_move(self, step: int, market_factors: tuple[float, ...]) -> float:
        horizon = self._settings.amm.informed_lookahead_steps
        if step + horizon >= len(market_factors):
            return 0.0
        return market_factors[step + horizon] - market_factors[step]

    def _draw_probability(self, probability: float) -> bool:
        return float(self._rng.random()) < probability

    def _random_int(self, low: int, high: int) -> int:
        return int(self._rng.integers(low, high + 1))


def _aggressive_limit_price(quote: Quote, side: Side) -> float:
    if side is Side.BUY:
        return quote.ask
    return quote.bid
