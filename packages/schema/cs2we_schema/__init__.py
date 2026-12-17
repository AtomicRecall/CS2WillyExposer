"""Shared data model and DB access for CS2WillyExposer.

The parsed demo data defined here is the permanent source of truth. Strat
records (see ``models.Strat``) are a derived, disposable layer computed on top
and may be deleted and recomputed without touching the underlying rounds/events.
"""

from cs2we_schema.config import Settings, get_settings
from cs2we_schema.db import Base, get_engine, session_scope

__all__ = [
    "Settings",
    "get_settings",
    "Base",
    "get_engine",
    "session_scope",
]
