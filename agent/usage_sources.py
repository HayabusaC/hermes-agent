"""Usage sources a provider declares for itself (wallet balance / actual spend).

Most routes can be priced from token counts. A reseller that only reports a
wallet cannot: its model ids have no price sheet, so the money it charged has to
be read from the vendor's own endpoint. That parsing is vendor-shaped and lives
in a plugin (`custom-usage`); this module is only the registry core asks.

Nothing registered = the behaviour before this seam existed: a user-defined
provider has no usage line and no actual-cost rows.
"""

from __future__ import annotations

from typing import Any, Optional, Protocol


class UsageSource(Protocol):
    """What a plugin implements. Every method must be safe to call on any slug."""

    def matches(self, slug: str) -> bool:
        """True when this source can answer for *slug* (a ``providers:`` key)."""
        ...

    def fetch(self, slug: str, *, base_url: str = "", api_key: str = "") -> Optional[Any]:
        """A usage snapshot for *slug*, or None. Must never raise."""
        ...

    def record_actual_cost(self, agent: Any, *, model: Optional[str] = None,
                           wait: bool = False) -> Optional[float]:
        """Book the spend this call really cost, if this source owns the route."""
        ...


_SOURCES: dict[str, UsageSource] = {}


def register_usage_source(source: UsageSource, *, source_id: str) -> None:
    """Register (or replace) a source under *source_id*.

    Replacing by id is what makes a plugin reload idempotent: a second
    registration of the same plugin must not double-book a turn's cost.
    """
    key = str(source_id or "").strip()
    if not key or source is None:
        return
    _SOURCES[key] = source


def unregister_usage_source(source_id: str) -> None:
    _SOURCES.pop(str(source_id or "").strip(), None)


def usage_sources() -> tuple[UsageSource, ...]:
    return tuple(_SOURCES.values())


def usage_source_for(slug: str) -> Optional[UsageSource]:
    """The first registered source that claims *slug*, or None."""
    name = str(slug or "").strip().lower()
    if not name:
        return None
    for source in _SOURCES.values():
        try:
            if source.matches(name):
                return source
        except Exception:  # a plugin's matcher must never break a picker read
            continue
    return None
