"""Automated market-making and venue simulation package."""

from miniedge.amm.flow import FlowDecision, SyntheticFlowGenerator
from miniedge.amm.matching import Fill, LimitOrderBook, MatchResult, RestingOrder
from miniedge.amm.service import AMMQuotingService, LiveDeskOrder
from miniedge.amm.venue import VenueApplyResult, VenueSimulator

__all__ = [
    "AMMQuotingService",
    "Fill",
    "FlowDecision",
    "LimitOrderBook",
    "LiveDeskOrder",
    "MatchResult",
    "RestingOrder",
    "SyntheticFlowGenerator",
    "VenueApplyResult",
    "VenueSimulator",
]
