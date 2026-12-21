"""Per-provider auxiliary routing overrides (task-keyed and provider-wide)."""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


def provider_aux_route(main_provider: str, task: Optional[str] = None) -> tuple[str, str] | None:
    """The (provider, model) an ``auto`` auxiliary task must use instead of *main_provider*.

    A profile can declare ``aux_routes`` (task -> ``{"provider", "model"}``) for explicit per-task
    routing, or legacy ``aux_route`` for a provider-wide fallback. Named custom providers may also
    declare ``providers.<name>.aux_routes.<task>`` in config.yaml. Task-specific routes may point at
    the main provider itself (e.g. 52ai approval -> 52ai/codex-auto-review); legacy ``aux_route``
    keeps the self-approval guard (provider != main). Returns None when nothing is declared.
    """
    provider_id = (main_provider or "").strip()
    if not provider_id or provider_id.lower() in {"auto", "moa"}:
        return None
    task_key = (task or "").strip()
    route: Any = None
    task_specific = False
    try:
        from providers import get_provider_profile

        profile = get_provider_profile(provider_id)
        task_routes = getattr(profile, "aux_routes", None)
        if task_key and isinstance(task_routes, dict):
            candidate = task_routes.get(task_key)
            if isinstance(candidate, dict):
                route = candidate
                task_specific = True
        if route is None:
            route = getattr(profile, "aux_route", None)
    except Exception:
        logger.debug("Auxiliary route override lookup failed for %s", provider_id, exc_info=True)
        route = None
    if route is None and task_key:
        try:
            from hermes_cli.config import load_config_readonly

            cfg = load_config_readonly() or {}
            config_key = provider_id.removeprefix("custom:")
            providers_cfg = cfg.get("providers") if isinstance(cfg, dict) else None
            entry = providers_cfg.get(config_key) if isinstance(providers_cfg, dict) else None
            routes = entry.get("aux_routes") if isinstance(entry, dict) else None
            candidate = routes.get(task_key) if isinstance(routes, dict) else None
            if isinstance(candidate, dict):
                route = candidate
                task_specific = True
        except Exception:
            logger.debug("Named custom provider aux_routes lookup failed for %s", provider_id, exc_info=True)
    if not isinstance(route, dict):
        return None
    provider = str(route.get("provider") or "").strip()
    model = str(route.get("model") or "").strip()
    if not provider or not model or provider.lower() in {"auto", "main"}:
        return None
    if not task_specific and provider.lower() == main_provider.lower():
        return None
    return provider, model
