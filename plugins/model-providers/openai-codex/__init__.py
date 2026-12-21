"""OpenAI Codex (Responses API) provider profile."""

from __future__ import annotations

import logging
from decimal import Decimal

from providers import register_provider
from providers.base import ProviderProfile

logger = logging.getLogger(__name__)


class OpenAICodexProfile(ProviderProfile):
    """ChatGPT/Codex OAuth: subscription-included, reported at the equivalent OpenAI list price.

    Same convention as the Antigravity profile: the usage is never invoiced (``status="included"``),
    but Hermes still reports what the same tokens would cost at OpenAI's published rates — the
    price the Models page shows for the row (official-docs snapshot, else models.dev). Hermes-side
    picker aliases (``-900k``, ``-persistent``, ``-fast``) price as the base model they wrap.
    """

    @staticmethod
    def _base_model(model: str) -> str:
        from agent.model_metadata import strip_codex_context_variant_suffix

        base = strip_codex_context_variant_suffix(model)
        if base.lower().endswith("-fast"):
            base = base[: -len("-fast")]
        return base

    def get_model_pricing(self, model: str) -> dict[str, float] | None:
        """Equivalent USD/M list price for the base model, so picker and accounting agree."""
        from agent.usage_pricing import CanonicalUsage, estimate_usage_cost

        base = self._base_model(model)
        sample = 1_000  # below every published whole-request tier threshold

        def per_million(field: str) -> float | None:
            try:
                result = estimate_usage_cost(base, CanonicalUsage(**{field: sample}), provider="openai")
            except Exception as exc:
                logger.debug("openai-codex: list price lookup failed for %r: %s", base, exc, exc_info=True)
                return None
            amount = getattr(result, "amount_usd", None)
            return float(amount) * (1_000_000 / sample) if amount is not None else None

        inp = per_million("input_tokens")
        out = per_million("output_tokens")
        read = per_million("cache_read_tokens")
        write = per_million("cache_write_tokens")
        if inp is None and out is None:
            return None
        return {
            "input": inp or 0.0,
            "output": out or 0.0,
            "cache_read": read or 0.0,
            "cache_write": write or 0.0,
        }

    def account_usage_policy(self) -> dict[str, str]:
        """Show the Codex quota windows as a persistent heading, matching Antigravity (ACP)."""
        return {"display_mode": "persistent"}

    def get_usage_cost(self, model: str, usage):
        """Codex's shape: ``status="included"`` plus the equivalent list-price estimate.

        A model with no published price stays "included" at zero rather than inventing one.
        """
        from agent.usage_pricing import CostResult, estimate_usage_cost

        amount = None
        source = "none"
        pricing_version = "included-route"
        try:
            estimate = estimate_usage_cost(self._base_model(model), usage, provider="openai")
            amount = getattr(estimate, "amount_usd", None)
            if amount is not None:
                source = str(getattr(estimate, "source", "none") or "none")
                pricing_version = str(getattr(estimate, "pricing_version", "") or pricing_version)
        except Exception as exc:  # a pricing miss must not break accounting
            logger.debug("openai-codex: cost estimate failed for %r: %s", model, exc, exc_info=True)
        if amount is None:
            return CostResult(
                amount_usd=Decimal(0), status="included", source="none", label="included",
                pricing_version=pricing_version,
                notes=("Codex subscription; no published price for this id",),
            )
        return CostResult(
            amount_usd=amount, status="included", source=source, label="included",
            pricing_version=pricing_version,
            notes=("Codex subscription: not invoiced; equivalent list price only",),
        )


openai_codex = OpenAICodexProfile(
    name="openai-codex", aliases=("codex", "openai_codex"), api_mode="codex_responses",
    env_vars=(),  # OAuth external — no API key
    base_url="https://chatgpt.com/backend-api/codex", auth_type="oauth_external",
)

register_provider(openai_codex)
