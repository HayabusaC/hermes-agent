"""Tests for agent.reasoning_effort — the canonical effort ladder + clamp.

This module is the single source of truth every transport and provider
profile uses to translate Hermes' internal effort ladder onto a wire's
supported vocabulary. The policy under test:

- supported levels pass through verbatim
- unsupported levels clamp to the nearest WEAKER supported level (never
  escalate above the ask, never invert the ladder)
- nothing weaker → weakest supported level
- "none" is never a degradation target (would silently disable thinking)
- declared overrides (vendor-documented roundings) win over nearest-weaker
- unknown supported-sets and bespoke level names pass through unchanged
"""

import pytest

from agent.reasoning_effort import (
    CODEX_GPT56_EFFORTS,
    EFFORT_LADDER,
    GLM52_EFFORTS,
    GLM52_OVERRIDES,
    KIMI_K2_EFFORTS,
    KIMI_K3_EFFORTS,
    KIMI_K3_OVERRIDES,
    OPENAI_COMPAT_WIRE_EFFORTS,
    clamp_effort,
    kimi_supported_efforts,
    requested_effort,
)
from hermes_constants import VALID_REASONING_EFFORTS


class TestLadderContract:
    def test_ladder_is_superset_of_valid_efforts(self):
        """The canonical ladder must cover every level users can configure —
        an internal level missing from the ladder would pass through clamps
        unchanged and leak to the wire (the #89503 class)."""
        for level in VALID_REASONING_EFFORTS:
            assert level in EFFORT_LADDER, level

    def test_no_declared_wire_set_contains_ultra(self):
        """ultra is internal vocabulary; every wire set must exclude it so it
        always clamps down."""
        import agent.reasoning_effort as mod

        for name in dir(mod):
            if name.endswith("_EFFORTS"):
                assert "ultra" not in getattr(mod, name), name


class TestClampEffort:
    def test_supported_levels_pass_through(self):
        for level in OPENAI_COMPAT_WIRE_EFFORTS:
            assert clamp_effort(level, OPENAI_COMPAT_WIRE_EFFORTS) == level

    def test_ultra_clamps_to_max_on_openai_wire(self):
        assert clamp_effort("ultra", OPENAI_COMPAT_WIRE_EFFORTS) == "max"

    def test_nearest_weaker_never_escalates(self):
        # xhigh against low..high → high (weaker), never max.
        assert clamp_effort("xhigh", ("low", "medium", "high", "max")) == "high"

    def test_floor_when_nothing_weaker(self):
        assert clamp_effort("minimal", ("low", "medium")) == "low"

    def test_none_is_never_a_degradation_target(self):
        # minimal against {none, low}: clamping to none would silently
        # disable thinking — must take low.
        assert clamp_effort("minimal", ("none", "low", "high")) == "low"

    def test_none_still_passes_through_when_requested(self):
        assert clamp_effort("none", ("none", "low", "high")) == "none"

    def test_unknown_supported_set_passes_through(self):
        assert clamp_effort("ultra", None) == "ultra"
        assert clamp_effort("ultra", []) == "ultra"

    def test_bespoke_level_passes_through(self):
        assert clamp_effort("turbo-9000", ("low", "high")) == "turbo-9000"

    def test_empty_effort_passes_through(self):
        assert clamp_effort(None, ("low",)) is None
        assert clamp_effort("", ("low",)) == ""

    def test_overrides_win(self):
        assert clamp_effort("medium", KIMI_K3_EFFORTS, KIMI_K3_OVERRIDES) == "high"
        assert clamp_effort("xhigh", KIMI_K3_EFFORTS, KIMI_K3_OVERRIDES) == "max"

    def test_override_ignored_when_target_unsupported(self):
        # An override pointing outside the supported set falls back to the
        # ladder walk instead of emitting an invalid level.
        assert clamp_effort("medium", ("low", "high"), {"medium": "max"}) == "low"

    def test_monotonic_over_full_ladder(self):
        """A stronger ask never resolves weaker than a weaker ask — for every
        declared wire set."""
        import agent.reasoning_effort as mod

        sets = [
            getattr(mod, name) for name in dir(mod) if name.endswith("_EFFORTS")
        ]
        enabled_ladder = [l for l in EFFORT_LADDER if l != "none"]
        for supported in sets:
            prev_rank = -1
            for level in enabled_ladder:
                out = clamp_effort(level, supported)
                rank = EFFORT_LADDER.index(out)
                assert rank >= prev_rank, (supported, level, out)
                prev_rank = rank


class TestKimiVocabulary:
    @pytest.mark.parametrize(
        "model",
        ["k3", "kimi-k3", "kimi-k3-cot", "moonshotai/kimi-k3", "k3-256k"],
    )
    def test_k3_slugs(self, model):
        assert kimi_supported_efforts(model) is KIMI_K3_EFFORTS

    @pytest.mark.parametrize(
        "model",
        ["kimi-k2.6", "moonshotai/kimi-k2-0905", "kimi-latest", "mk3000", None],
    )
    def test_k2_era_slugs(self, model):
        assert kimi_supported_efforts(model) is KIMI_K2_EFFORTS


class TestGlm52Vocabulary:
    def test_two_level_set(self):
        assert clamp_effort("ultra", GLM52_EFFORTS, GLM52_OVERRIDES) == "max"
        assert clamp_effort("xhigh", GLM52_EFFORTS, GLM52_OVERRIDES) == "max"
        # GLM's floor is high — weaker asks land there.
        assert clamp_effort("low", GLM52_EFFORTS, GLM52_OVERRIDES) == "high"
        assert clamp_effort("medium", GLM52_EFFORTS, GLM52_OVERRIDES) == "high"


class TestCodexVocabulary:
    def test_minimal_and_ultra(self):
        assert clamp_effort("minimal", CODEX_GPT56_EFFORTS) == "low"
        assert clamp_effort("ultra", CODEX_GPT56_EFFORTS) == "max"

    def test_per_model_max_support(self):
        """Live-verified (Aug 2026, #68365): 'max' is gpt-5.6-only — gpt-5.5
        rejects it ("Supported values are: 'none','low','medium','high',
        'xhigh'"); 'minimal' is rejected by both generations."""
        from agent.reasoning_effort import (
            CODEX_GPT56_EFFORTS,
            CODEX_LEGACY_EFFORTS,
            codex_supported_efforts,
        )

        assert codex_supported_efforts("gpt-5.6") is CODEX_GPT56_EFFORTS
        assert codex_supported_efforts("gpt-5.6-codex") is CODEX_GPT56_EFFORTS
        assert codex_supported_efforts("gpt-5.5") is CODEX_LEGACY_EFFORTS
        assert codex_supported_efforts("o5-pro") is CODEX_LEGACY_EFFORTS
        # The consequential clamps:
        assert clamp_effort("max", CODEX_GPT56_EFFORTS) == "max"
        assert clamp_effort("max", CODEX_LEGACY_EFFORTS) == "xhigh"
        assert clamp_effort("ultra", CODEX_LEGACY_EFFORTS) == "xhigh"
        assert clamp_effort("minimal", CODEX_LEGACY_EFFORTS) == "low"

    @pytest.mark.parametrize("model,request_,wire", [
        # api.openai.com "Supported values are: …" (live 2026-11-04): these 400 on xhigh, gpt-5/o3 on none too.
        ("gpt-5.1", "xhigh", "high"), ("openai/gpt-5.1-2025-11-13", "max", "high"), ("gpt-5", "xhigh", "high"),
        ("o3", "max", "high"), ("o3-pro", "minimal", "low"),
        ("gpt-5-pro", "medium", "high"), ("gpt-5.5-pro", "low", "medium"),
        # Wider ladders are untouched.
        ("gpt-5.2", "xhigh", "xhigh"), ("gpt-5.1-codex-max", "xhigh", "xhigh"), ("gpt-5.6", "max", "max"),
    ])
    def test_older_openai_models_get_their_own_narrower_ladder(self, model, request_, wire):
        from agent.reasoning_effort import codex_supported_efforts

        assert clamp_effort(request_, codex_supported_efforts(model)) == wire

    @pytest.mark.parametrize(
        "model",
        ["gpt-daybreak-blue-latest", "gpt-daybreak-blue-latest-900k"],
    )
    def test_daybreak_alias_uses_gpt56_max_support(self, model):
        """Daybreak Blue is a GPT-5.6 Sol alias, so its base and 900k picker
        slugs must preserve Sol's max reasoning level."""
        from agent.reasoning_effort import codex_supported_efforts

        supported = codex_supported_efforts(model)
        assert clamp_effort("max", supported) == "max"
        assert clamp_effort("ultra", supported) == "max"


class TestAstraFamilyVocabulary:
    """The Astra line is matched by slug SHAPE, not a frozen list.

    Every generation takes the same ``low..max`` vocabulary, and a generation the frozen
    lists never saw must not fall back to the legacy ladder — that is exactly how 6.3
    shipped into Hermes without ``max`` (its slug was absent from ``ASTRA_MODEL_IDS``, so
    ``max`` clamped down to ``xhigh``)."""

    @pytest.mark.parametrize(
        "model",
        [
            "gpt-6-astra",
            "gpt-6.2-astra",
            "gpt-6.3-astra",
            "gpt-6.3-astra-900k",
            "openai/gpt-6.3-astra",
            "gpt-6.4-astra",
        ],
    )
    def test_astra_generations_keep_max(self, model):
        from agent.reasoning_effort import (
            CODEX_ASTRA_EFFORTS,
            codex_supported_efforts,
            is_astra_model,
        )

        assert is_astra_model(model)
        assert codex_supported_efforts(model) is CODEX_ASTRA_EFFORTS
        assert clamp_effort("max", codex_supported_efforts(model)) == "max"

    def test_astra_has_no_disable_levels(self):
        """``none``/``minimal`` 400 on Astra; the picker must not offer them."""
        from agent.reasoning_effort import codex_supported_efforts

        supported = codex_supported_efforts("gpt-6.3-astra")
        assert "none" not in supported
        assert "minimal" not in supported

    @pytest.mark.parametrize("model", ["gpt-6-astra-mini", "gpt-6.3-astra-pro", "gpt-5.1-codex-max"])
    def test_astra_lookalikes_stay_legacy(self, model):
        from agent.reasoning_effort import (
            CODEX_LEGACY_EFFORTS,
            codex_supported_efforts,
            is_astra_model,
        )

        assert not is_astra_model(model)
        assert codex_supported_efforts(model) is CODEX_LEGACY_EFFORTS

    def test_app_server_exposes_ultra_only_where_max_exists(self):
        """``ultra`` is codex's own harness mode: offered on the app-server runtime only when
        the model's ladder reaches ``max``, and never on a legacy model."""
        from agent.reasoning_effort import route_supported_efforts

        astra = route_supported_efforts("openai-codex", "gpt-6.3-astra", "codex_app_server")
        # upstream appends persistent after ultra, so assert membership rather than position
        assert "ultra" in astra and "max" in astra and "persistent" in astra
        assert "ultra" not in route_supported_efforts("openai-codex", "gpt-6.3-astra", "codex_responses")
        assert "ultra" not in route_supported_efforts("openai-codex", "gpt-5.5", "codex_app_server")


class TestGpt61TerraVocabulary:
    """Terra takes the GPT-5.6 vocabulary, not Astra's no-disable one.

    Live 2026-12-12 on the Codex route: ``none`` → 200, ``max`` → 200, ``minimal`` → 400 with
    "Supported values are: 'none', 'low', 'medium', 'high', 'xhigh', and 'max'". The slug matched no
    list before, so it fell to CODEX_LEGACY_EFFORTS and ``max`` silently clamped to ``xhigh``.
    """

    @pytest.mark.parametrize("model", ["gpt-6.1-terra", "gpt-6.1-terra-900k", "openai/gpt-6.1-terra"])
    def test_terra_keeps_max_and_none(self, model):
        from agent.reasoning_effort import CODEX_GPT56_EFFORTS, clamp_effort, codex_supported_efforts

        assert codex_supported_efforts(model) is CODEX_GPT56_EFFORTS
        assert "max" in codex_supported_efforts(model)
        assert "none" in codex_supported_efforts(model)
        assert clamp_effort("max", codex_supported_efforts(model)) == "max"

    def test_terra_is_not_astra_gated(self):
        from agent.reasoning_effort import is_astra_model

        assert not is_astra_model("gpt-6.1-terra")


class TestRequestedEffort:
    def test_extracts_effort(self):
        assert requested_effort({"enabled": True, "effort": "High"}) == "high"

    def test_none_when_absent_or_disabled(self):
        assert requested_effort(None) is None
        assert requested_effort({}) is None
        assert requested_effort({"enabled": False, "effort": "high"}) is None
        assert requested_effort("not-a-dict") is None
        assert requested_effort({"effort": ""}) is None
