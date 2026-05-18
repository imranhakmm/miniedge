"""YAML loaders for ETF instruments, clients, and runtime settings."""

from pathlib import Path
from typing import Any, TypeVar, cast

import yaml
from pydantic import BaseModel

from miniedge.schemas.config import ClientRoster, InstrumentUniverse, Settings

ModelT = TypeVar("ModelT", bound=BaseModel)


def _load_yaml_model(path: Path, model: type[ModelT]) -> ModelT:
    """Load a YAML file and validate it as the requested pydantic model."""
    raw_text = path.read_text(encoding="utf-8")
    payload = cast(dict[str, Any], yaml.safe_load(raw_text))
    return model.model_validate(payload)


def load_instruments(path: str | Path) -> InstrumentUniverse:
    """Load ETF universe reference data from YAML."""
    return _load_yaml_model(Path(path), InstrumentUniverse)


def load_clients(path: str | Path) -> ClientRoster:
    """Load client credit and tier reference data from YAML."""
    return _load_yaml_model(Path(path), ClientRoster)


def load_settings(path: str | Path) -> Settings:
    """Load runtime settings that drive all trading mechanics."""
    return _load_yaml_model(Path(path), Settings)
