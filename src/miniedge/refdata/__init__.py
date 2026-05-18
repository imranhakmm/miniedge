"""Reference-data loading and typed accessors."""

from miniedge.refdata.loader import load_clients, load_instruments, load_settings
from miniedge.refdata.repository import ReferenceData

__all__ = ["ReferenceData", "load_clients", "load_instruments", "load_settings"]
