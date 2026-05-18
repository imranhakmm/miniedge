"""Typed reference-data accessors used by services."""

from __future__ import annotations

from collections.abc import Iterable

from miniedge.schemas.config import ClientConfig, ClientRoster, InstrumentConfig, InstrumentUniverse


class ReferenceData:
    """Read-only access layer for instruments, baskets, and clients."""

    def __init__(self, instruments: InstrumentUniverse, clients: ClientRoster) -> None:
        self._instruments = {instrument.symbol: instrument for instrument in instruments.instruments}
        self._clients = {client.client_id: client for client in clients.clients}
        self._constituent_to_etfs = self._build_constituent_index(instruments.instruments)

    def get_instrument(self, symbol: str) -> InstrumentConfig:
        """Return one ETF config or raise a clear error for unknown symbols."""
        try:
            return self._instruments[symbol]
        except KeyError as exc:
            raise KeyError(f"unknown instrument: {symbol}") from exc

    def get_client(self, client_id: str) -> ClientConfig:
        """Return one client config or raise a clear error for unknown clients."""
        try:
            return self._clients[client_id]
        except KeyError as exc:
            raise KeyError(f"unknown client: {client_id}") from exc

    def instruments(self) -> tuple[InstrumentConfig, ...]:
        """Return all configured ETFs in deterministic symbol order."""
        return tuple(self._instruments[symbol] for symbol in sorted(self._instruments))

    def clients(self) -> tuple[ClientConfig, ...]:
        """Return all configured clients in deterministic client-id order."""
        return tuple(self._clients[client_id] for client_id in sorted(self._clients))

    def etfs_for_constituent(self, ticker: str) -> tuple[str, ...]:
        """Return ETF symbols whose basket contains a constituent ticker."""
        return self._constituent_to_etfs.get(ticker, ())

    @staticmethod
    def _build_constituent_index(
        instruments: Iterable[InstrumentConfig],
    ) -> dict[str, tuple[str, ...]]:
        index: dict[str, list[str]] = {}
        for instrument in instruments:
            for leg in instrument.basket:
                index.setdefault(leg.ticker, []).append(instrument.symbol)
        return {ticker: tuple(sorted(symbols)) for ticker, symbols in index.items()}
