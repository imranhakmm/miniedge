"""Shared pytest fixtures for MiniEdge foundation tests."""

from pathlib import Path

import pytest

from miniedge.refdata import ReferenceData, load_clients, load_instruments, load_settings
from miniedge.schemas.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def project_root() -> Path:
    """Return the MiniEdge repository root."""
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def settings(project_root: Path) -> Settings:
    """Load runtime settings from the checked-in YAML config."""
    return load_settings(project_root / "config" / "settings.yaml")


@pytest.fixture(scope="session")
def refdata(project_root: Path) -> ReferenceData:
    """Load the configured ETF universe and client roster."""
    instruments = load_instruments(project_root / "config" / "instruments.yaml")
    clients = load_clients(project_root / "config" / "clients.yaml")
    return ReferenceData(instruments, clients)
