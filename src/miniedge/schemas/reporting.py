"""End-of-day reporting schemas shared by harness, analytics, and UI."""

from datetime import datetime

from pydantic import Field

from miniedge.common.time import utc_now
from miniedge.schemas.base import EventEnvelope, VersionedModel


class LatencyReport(VersionedModel):
    """Latency percentiles for one instrumented hop."""

    hop_name: str
    p50_ms: float = Field(ge=0)
    p95_ms: float = Field(ge=0)
    p99_ms: float = Field(ge=0)
    sample_count: int = Field(ge=0)
    ts: datetime = Field(default_factory=utc_now)


class EODReport(EventEnvelope):
    """Structured end-of-day analytics report for one deterministic scenario run."""

    scenario: str
    seed: int
    minutes: int
    speed: float
    run_id: str
    hypothesis: str
    output_dir: str
    event_log_path: str
    duckdb_path: str
    json_report_path: str
    markdown_report_path: str
    total_trades: int = Field(ge=0)
    booked_trades: int = Field(ge=0)
    rejected_trades: int = Field(ge=0)
    rfq_capture_rate: float = Field(ge=0, le=1)
    win_rate_by_client_tier: dict[str, float]
    volume_by_channel: dict[str, int]
    pnl_by_channel: dict[str, float]
    markout_bps: dict[str, float]
    pnl_attribution: dict[str, float]
    inventory_avg_abs_utilisation: dict[str, float]
    inventory_peak_abs_utilisation: dict[str, float]
    latency_reports: tuple[LatencyReport, ...]
    create_redeem_signal_count: int = Field(ge=0)
    create_redeem_estimated_edge_bps: float
    trace_correlation_id: str | None = None
    rejected_validation_check: str | None = None
    ts: datetime = Field(default_factory=utc_now)
