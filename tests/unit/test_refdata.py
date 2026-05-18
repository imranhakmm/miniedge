"""Tests for YAML-backed reference data."""

from miniedge.refdata import ReferenceData
from miniedge.schemas import LiquidityTier
from miniedge.schemas.config import Settings


def test_refdata_loads_instrument_universe(refdata: ReferenceData) -> None:
    """Configured ETFs are available through typed accessors."""
    instruments = refdata.instruments()
    mega = refdata.get_instrument("MEGA")

    assert len(instruments) == 8
    assert mega.liquidity_tier is LiquidityTier.TIER_1
    assert len(mega.basket) >= 5
    assert "MEGA" in refdata.etfs_for_constituent("MGA1")


def test_refdata_loads_client_roster(refdata: ReferenceData) -> None:
    """Configured clients expose tier, credit, and spread multiplier data."""
    client = refdata.get_client("CITADEL_AM")

    assert client.active
    assert client.credit_limit > 0
    assert client.spread_multiplier < 1.0


def test_settings_load_with_spread_tiers(settings: Settings) -> None:
    """Runtime settings parse enum-keyed spread constants."""
    assert settings.spread.base_spread_bps[LiquidityTier.TIER_1] < (
        settings.spread.base_spread_bps[LiquidityTier.TIER_3]
    )
    assert settings.booking.sqlite_path.endswith(".sqlite")
