"""Pydantic configuration models for refdata and runtime settings."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

from miniedge.schemas.enums import ClientTier, HedgeType, LiquidityTier


class ConfigModel(BaseModel):
    """Strict base model for YAML-backed configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class BasketLegConfig(ConfigModel):
    """One constituent leg in an ETF creation unit basket."""

    ticker: str
    shares_per_unit: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    initial_price: float = Field(gt=0)


class InstrumentConfig(ConfigModel):
    """ETF instrument configuration used by pricing, booking, and risk."""

    symbol: str
    name: str
    active: bool
    listing_currency: str = Field(min_length=3, max_length=3)
    liquidity_tier: LiquidityTier
    creation_unit_size: int = Field(gt=0)
    adv_shares: int = Field(gt=0)
    max_clip_size: int = Field(gt=0)
    inventory_limit: int = Field(gt=0)
    cash_component: float
    ap_creation_fee_bps: float = Field(ge=0)
    ap_redemption_fee_bps: float = Field(ge=0)
    basket: tuple[BasketLegConfig, ...]

    @model_validator(mode="after")
    def basket_must_be_tradeable(self) -> "InstrumentConfig":
        """Ensure the ETF has enough constituents to produce meaningful iNAV."""
        if len(self.basket) < 5:
            raise ValueError("ETF baskets must contain at least five constituents")
        if self.max_clip_size > self.adv_shares:
            raise ValueError("max clip size must not exceed ADV")
        return self


class InstrumentUniverse(ConfigModel):
    """All configured ETFs available to the simulator."""

    instruments: tuple[InstrumentConfig, ...]

    @model_validator(mode="after")
    def symbols_must_be_unique(self) -> "InstrumentUniverse":
        """Prevent duplicate ETF symbols from creating ambiguous routing."""
        symbols = [instrument.symbol for instrument in self.instruments]
        if len(symbols) != len(set(symbols)):
            raise ValueError("instrument symbols must be unique")
        if len(self.instruments) < 8:
            raise ValueError("at least eight ETFs are required")
        return self


class ClientConfig(ConfigModel):
    """Client credit and pricing relationship data."""

    client_id: str
    display_name: str
    tier: ClientTier
    credit_limit: float = Field(gt=0)
    spread_multiplier: float = Field(gt=0)
    active: bool = True


class ClientRoster(ConfigModel):
    """Configured RFQ clients."""

    clients: tuple[ClientConfig, ...]

    @model_validator(mode="after")
    def client_ids_must_be_unique(self) -> "ClientRoster":
        """Prevent duplicate client IDs from corrupting credit checks."""
        client_ids = [client.client_id for client in self.clients]
        if len(client_ids) != len(set(client_ids)):
            raise ValueError("client IDs must be unique")
        if len(self.clients) < 10:
            raise ValueError("at least ten clients are required")
        return self


class MarketDataSettings(ConfigModel):
    """Synthetic feed controls for correlated constituent ticks and FX."""

    tick_rate_hz: float = Field(gt=0)
    trading_day_seconds: float = Field(gt=0)
    drift_bps_per_day: float
    market_vol_bps_per_sqrt_day: float = Field(gt=0)
    idiosyncratic_vol_bps_per_sqrt_day: float = Field(gt=0)
    beta_min: float = Field(gt=0)
    beta_max: float = Field(gt=0)
    idiosyncratic_vol_min_bps: float = Field(gt=0)
    idiosyncratic_vol_max_bps: float = Field(gt=0)
    fx_vol_bps_per_sqrt_day: float = Field(gt=0)
    default_spread_bps: float = Field(gt=0)
    etf_tape_spread_bps: float = Field(gt=0)
    etf_premium_mean_reversion: float = Field(gt=0)
    etf_premium_vol_bps_per_sqrt_day: float = Field(gt=0)

    @model_validator(mode="after")
    def ranges_must_be_ordered(self) -> "MarketDataSettings":
        """Validate deterministic beta and idiosyncratic-vol generation ranges."""
        if self.beta_max < self.beta_min:
            raise ValueError("beta_max must be greater than or equal to beta_min")
        if self.idiosyncratic_vol_max_bps < self.idiosyncratic_vol_min_bps:
            raise ValueError("idiosyncratic_vol_max_bps must be >= idiosyncratic_vol_min_bps")
        return self


class SpreadSettings(ConfigModel):
    """Named spread-model constants used by AMM and RFQ pricing."""

    base_spread_bps: dict[LiquidityTier, float]
    volatility_window: int = Field(gt=1)
    volatility_floor: float = Field(ge=0)
    volatility_scale: float = Field(gt=0)
    reference_vol: float = Field(gt=0)
    vol_floor: float = Field(gt=0)
    vol_cap: float = Field(gt=0)
    ewma_lambda: float = Field(gt=0, lt=1)
    default_quote_size: int = Field(gt=0)
    size_factor_scale: float = Field(ge=0)
    size_alpha: float = Field(ge=0)
    inventory_skew_bps: float = Field(ge=0)
    fair_value_drift_cap_bps: float = Field(ge=0)
    quote_validity_ms: int = Field(gt=0)
    basket_execution_cost_bps: float = Field(ge=0)

    @model_validator(mode="after")
    def vol_caps_must_be_ordered(self) -> "SpreadSettings":
        """Ensure volatility multiplier clamps are sensible."""
        if self.vol_cap < self.vol_floor:
            raise ValueError("vol_cap must be greater than or equal to vol_floor")
        return self


class RFQSettings(ConfigModel):
    """RFQ lifecycle, last-look, and size-impact parameters."""

    validity_ms: int = Field(gt=0)
    last_look_tolerance_bps: float = Field(gt=0)
    size_impact_scale: float = Field(ge=0)
    size_impact_alpha: float = Field(ge=0)
    size_impact_gamma: float = Field(gt=0)
    base_rfq_half_spread_bps: dict[LiquidityTier, float]
    client_tier_multipliers: dict[ClientTier, float]
    timeout_scan_ms: int = Field(gt=0)

    @property
    def quote_validity_ms(self) -> int:
        """Alias used by RFQ gateway wording and docs."""
        return self.validity_ms


class AMMSettings(ConfigModel):
    """Execution-layer controls for venue latency, quote lifecycle, and flow agents."""

    venue_latency_ms: int = Field(ge=0)
    book_depth: int = Field(gt=0)
    stale_check_interval_ms: int = Field(gt=0)
    max_quote_staleness_ms: int = Field(gt=0)
    noise_order_probability: float = Field(ge=0, le=1)
    noise_market_order_ratio: float = Field(ge=0, le=1)
    informed_order_probability: float = Field(ge=0, le=1)
    informed_lookahead_steps: int = Field(gt=0)
    informed_move_threshold_bps: float = Field(ge=0)
    flow_min_size: int = Field(gt=0)
    flow_max_size: int = Field(gt=0)

    @model_validator(mode="after")
    def size_range_must_be_ordered(self) -> "AMMSettings":
        """Validate synthetic flow size bounds."""
        if self.flow_max_size < self.flow_min_size:
            raise ValueError("flow_max_size must be >= flow_min_size")
        return self


class BookingSettings(ConfigModel):
    """Booking controls for validation and persistence."""

    fat_finger_bps: float = Field(gt=0)
    price_band_bps: float = Field(gt=0)
    max_clip_size_by_tier: dict[LiquidityTier, int]
    settlement_currencies: tuple[str, ...]
    sqlite_path: str
    hedge_mode: HedgeType
    recognised_venues: tuple[str, ...]


class RiskSettings(ConfigModel):
    """Risk publication and mark-to-market controls."""

    publish_interval_ms: int = Field(gt=0)
    desk_loss_limit: float = Field(gt=0)
    soft_utilisation_limit: float = Field(gt=0, le=1)
    markout_horizon_steps: int = Field(gt=0)


class ClientSimSettings(ConfigModel):
    """Deterministic client-flow controls for RFQs and venue orders."""

    rfq_probability: float = Field(ge=0, le=1)
    venue_flow_probability: float = Field(ge=0, le=1)
    tier_1_weight: float = Field(gt=0)
    tier_2_weight: float = Field(gt=0)
    tier_3_weight: float = Field(gt=0)
    min_size_adv_fraction: float = Field(gt=0)
    max_size_adv_fraction: float = Field(gt=0)
    base_acceptance: float = Field(ge=0, le=1)
    spread_sensitivity: float = Field(gt=0)
    tier_1_sensitivity_multiplier: float = Field(gt=0)
    tier_2_sensitivity_multiplier: float = Field(gt=0)
    tier_3_sensitivity_multiplier: float = Field(gt=0)

    @model_validator(mode="after")
    def size_fractions_must_be_ordered(self) -> "ClientSimSettings":
        """Validate RFQ size draw bounds."""
        if self.max_size_adv_fraction < self.min_size_adv_fraction:
            raise ValueError("max_size_adv_fraction must be >= min_size_adv_fraction")
        return self


class LatencySettings(ConfigModel):
    """Latency alert thresholds for service health and analytics."""

    warn_threshold_ms: int = Field(gt=0)


class Settings(ConfigModel):
    """Top-level runtime settings loaded from `config/settings.yaml`."""

    market_data: MarketDataSettings
    spread: SpreadSettings
    rfq: RFQSettings
    amm: AMMSettings
    booking: BookingSettings
    risk: RiskSettings
    clientsim: ClientSimSettings
    latency: LatencySettings
