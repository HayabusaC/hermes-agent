"""Provider companion filter discovery (user-layer conventions).

A companion plugin at ``$HERMES_HOME/plugins/<provider>-portal/filters.py`` can own
provider-specific catalog filtering/normalization without core imports:

* ``filter_model_ids(ids)`` -> filtered picker/curated ids
* ``raw_catalog()`` -> normalized raw rows for the Models page

Missing/broken filter modules fail open, so a provider stays usable.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_PROVIDER_ALIASES = {"or": "openrouter"}
_MODULE_CACHE: dict[str, tuple[tuple[int, int] | None, Any]] = {}


def _provider_key(provider: str) -> str:
    key = str(provider or "").strip().lower()
    return _PROVIDER_ALIASES.get(key, key)


def _filters_path(provider: str) -> Path | None:
    key = _provider_key(provider)
    if not key:
        return None
    from hermes_constants import get_hermes_home

    path = get_hermes_home() / "plugins" / f"{key}-portal" / "filters.py"
    return path if path.is_file() else None


def _load_filters(provider: str) -> Any:
    key = _provider_key(provider)
    path = _filters_path(key)
    if path is None:
        return None
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None
    cached = _MODULE_CACHE.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        name = f"_hermes_provider_filter_{key.replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _MODULE_CACHE[key] = (stamp, module)
        return module
    except Exception:
        logger.debug("provider filter load failed for %s", provider, exc_info=True)
        return None


def filter_model_ids(provider: str, model_ids: list[str]) -> list[str]:
    """Apply the provider companion's ``filter_model_ids``; fail open."""
    module = _load_filters(provider)
    fn = getattr(module, "filter_model_ids", None) if module is not None else None
    if not callable(fn):
        return list(model_ids)
    try:
        return list(fn(list(model_ids)))
    except Exception:
        logger.debug("provider filter_model_ids failed for %s", provider, exc_info=True)
        return list(model_ids)


def raw_catalog(provider: str) -> Any:
    """Return the provider companion's normalized raw catalog, or None."""
    module = _load_filters(provider)
    fn = getattr(module, "raw_catalog", None) if module is not None else None
    if not callable(fn):
        return None
    try:
        return fn()
    except Exception:
        logger.debug("provider raw_catalog failed for %s", provider, exc_info=True)
        return None
