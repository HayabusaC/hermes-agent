"""Authoritative context-window hints for pickers and Models pages.

Codex OAuth enforces lower windows than the direct OpenAI API catalog, and ACP/side-task
profiles expose their real window through ``live_context_length`` rather than
``get_model_context_length``. This keeps the display surfaces aligned with runtime.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def display_context_window(slug: str, model: str, profile: Any, api_url: str = "") -> int | None:
    """Return the provider's authoritative context window for display, or None."""
    if profile is not None:
        try:
            live = profile.live_context_length(model, api_key="", base_url=api_url)
            if live:
                return int(live)
        except Exception:
            logger.debug("live_context_length lookup failed for %s/%s", slug, model, exc_info=True)
    if slug == "openai-codex":
        try:
            from agent.model_metadata import get_model_context_length

            ctx = get_model_context_length(model, base_url=api_url, provider=slug)
            return int(ctx) if ctx else None
        except Exception:
            logger.debug("codex context lookup failed for %s", model, exc_info=True)
    return None
