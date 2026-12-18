"""Codex persistent mode: the client half of the contract (agent.codex_persistent)."""

from __future__ import annotations

import json

import pytest

from agent import codex_persistent as cp
from agent.reasoning_effort import PERSISTENT_LEVEL, clamp_effort, route_supported_efforts

ENTRY = {
    "slug": "gpt-6.3-astra",
    "supported_reasoning_levels": [
        {"effort": "low"},
        {"effort": "max"},
        {"effort": PERSISTENT_LEVEL, "description": "Keep working on long-running tasks"},
    ],
    "model_messages": {
        "persistent_instructions": "Be thorough. Ask {{ approval_request_channel }} {{ async_message_tool }}.",
        "persistent_turn_budget": {
            "instructions": "Use the budget. You can use clock.curr_time to check the time.",
            "deadline_template": "The task deadline is {{ deadline }}.",
            "budget_seconds": 86_400,
            "refresh_interval_seconds": 43_200,
        },
    },
}


@pytest.fixture(autouse=True)
def cached_catalog(tmp_path, monkeypatch):
    cache = tmp_path / "catalog.json"
    cache.write_text(json.dumps({"gpt-6.3-astra": ENTRY}), encoding="utf-8")
    monkeypatch.setattr(cp, "_cache_path", lambda: cache)
    monkeypatch.setattr(cp, "_SUPPORT_CACHE", {})
    monkeypatch.setattr(cp, "_DEADLINES", {})
    monkeypatch.setattr(cp, "_save_cache", lambda data: None)
    return cache


@pytest.fixture(autouse=True)
def _seed_persistent_catalog(tmp_path, monkeypatch):
    """pytest isolates HERMES_HOME, so the on-disk catalog cache is absent: seed the entry every
    test needs (supports_persistent reads that file)."""
    cache = tmp_path / "module-catalog.json"
    cache.write_text(json.dumps({"gpt-6.3-astra": ENTRY}), encoding="utf-8")
    monkeypatch.setattr(cp, "_cache_path", lambda: cache)
    monkeypatch.setattr(cp, "_SUPPORT_CACHE", {})
    return cache


class TestRendering:
    def test_both_blocks_and_template_replacement(self):
        text = cp.render(ENTRY, "2026-12-13T00:00:00Z", async_tool="send_message")
        assert text.startswith("<persistent_mode>")
        assert "Be thorough." in text
        assert "{{" not in text  # every placeholder resolved
        assert "<developer_instructions>Use the budget." in text
        assert "The task deadline is 2026-12-13T00:00:00Z." in text

    def test_clock_mention_becomes_the_shell_hint(self):
        text = cp.render(ENTRY, "2026-12-13T00:00:00Z")
        assert "clock.curr_time" not in text
        assert cp.CLOCK_HINT in text

    def test_harness_capabilities_are_named(self):
        # codex-rs has sleep/async-message tools; here the shell waits and text already streams.
        text = cp.render(ENTRY, "2026-12-13T00:00:00Z")
        assert cp.WAIT_HINT in text and "sleep" in cp.WAIT_HINT
        assert "Interim updates need no tool" in text

    def test_instructions_for_is_none_unless_the_mode_is_requested(self):
        assert cp.instructions_for("gpt-6.3-astra", "s", requested_effort="max") is None
        assert cp.instructions_for("gpt-6.3-astra", "s", requested_effort=PERSISTENT_LEVEL)


class TestDeadline:
    def test_budget_starts_at_the_first_request(self):
        deadline = cp.deadline_for("s", ENTRY, now=1_000_000.0)
        assert deadline == "1970-01-13T13:46:40Z"  # 1_000_000 s + 86_400 s

    def test_deadline_is_stable_until_the_refresh_interval_elapses(self):
        first = cp.deadline_for("s", ENTRY, now=1_000_000.0)
        assert cp.deadline_for("s", ENTRY, now=1_000_000.0 + 43_199) == first
        renewed = cp.deadline_for("s", ENTRY, now=1_000_000.0 + 43_200)
        assert renewed != first  # the catalog's refresh_interval_seconds moved the window

    def test_a_new_user_turn_restarts_the_window(self):
        first = cp.deadline_for("s", ENTRY, now=1_000_000.0, turn_index=1)
        later = cp.deadline_for("s", ENTRY, now=1_000_060.0, turn_index=1)
        assert later == first  # same turn, only 60s in
        assert cp.deadline_for("s", ENTRY, now=1_000_120.0, turn_index=2) != first

    def test_scopes_do_not_share_a_budget(self):
        a = cp.deadline_for("a", ENTRY, now=1_000_000.0)
        b = cp.deadline_for("b", ENTRY, now=1_000_100.0)
        assert a != b


class TestVocabulary:
    def test_level_is_offered_only_where_the_route_supports_it(self):
        # Upstream owns the route gate now (route_supports_persistent_reasoning): gpt-6.3-astra on
        # the official Codex route offers persistent, a model without the mode does not.
        assert PERSISTENT_LEVEL in route_supported_efforts("openai-codex", "gpt-6.3-astra")
        assert PERSISTENT_LEVEL not in route_supported_efforts("openai-codex", "gpt-5.6-sol")

    def test_clamp_never_remaps_the_mode(self):
        # The transport omits `reasoning` for this value; clamping it onto a rung would silently
        # turn the mode into an effort the wire then rejects.
        supported = route_supported_efforts("openai-codex", "gpt-6.3-astra")
        assert clamp_effort(PERSISTENT_LEVEL, supported) == PERSISTENT_LEVEL
        assert clamp_effort("max", supported) == "max"


class TestPickerAlias:
    """`persistent` surfaces as its own model row, not as a rung of the effort ladder."""

    def test_alias_helpers(self):
        assert cp.is_persistent_alias("gpt-6.3-astra-persistent")
        assert not cp.is_persistent_alias("gpt-6.3-astra")
        assert cp.bare_model("gpt-6.3-astra-persistent") == "gpt-6.3-astra"
        assert cp.bare_model("gpt-6.3-astra-persistent-900k") == "gpt-6.3-astra"
        # the alias resolves the same catalog entry
        assert cp.supports_persistent("gpt-6.3-astra-persistent")

    def test_variants_added_only_where_the_catalog_supports_it(self, monkeypatch):
        from hermes_cli.codex_models import _add_persistent_variants

        monkeypatch.setattr(cp, "supports_persistent", lambda m: m.startswith("gpt-6.3-astra"))
        rows = _add_persistent_variants(["gpt-5.6-sol", "gpt-6.3-astra", "gpt-6.3-astra-persistent"])
        assert rows == ["gpt-5.6-sol", "gpt-6.3-astra", "gpt-6.3-astra-persistent"]

    def test_the_alias_never_reaches_the_wire(self):
        from agent.model_metadata import strip_codex_context_variant_suffix

        assert strip_codex_context_variant_suffix("gpt-6.3-astra-persistent") == "gpt-6.3-astra"
        assert strip_codex_context_variant_suffix("gpt-6.3-astra-persistent-900k") == "gpt-6.3-astra"

    def test_transport_treats_the_alias_as_the_mode(self):
        from agent.transports.codex import ResponsesApiTransport

        transport = ResponsesApiTransport()
        params = dict(
            provider="openai-codex",
            base_url="https://chatgpt.com/backend-api/codex",
            is_codex_backend=True,
            session_id="alias-verify",
            cache_scope_id="alias-verify",
            reasoning_config={"enabled": True, "effort": "medium"},  # the row overrides the rung
            instructions="BASE",
        )
        kwargs = transport.build_kwargs(
            model="gpt-6.3-astra-persistent",
            messages=[{"role": "system", "content": "BASE"}, {"role": "user", "content": "hi"}],
            tools=None,
            **params,
        )
        import json

        blob = json.dumps(kwargs, ensure_ascii=False)
        assert kwargs["model"] == "gpt-6.3-astra"          # alias stripped
        # Codex OAuth wire shape (upstream): local persistent -> reasoning.effort = "disabled".
        assert kwargs["reasoning"]["effort"] == "disabled"
        assert "<persistent_mode>" in blob and "The task deadline is" in blob


class TestPickerShape:
    """`-persistent` is its own row; `-900k` (base and persistent alike) is the row's switch."""

    def test_finalizer_emits_the_row_and_its_context_sibling(self, monkeypatch):
        from hermes_cli.codex_models import _finalize_codex_models

        monkeypatch.setattr(cp, "supports_persistent", lambda m: cp.bare_model(m) == "gpt-6.3-astra")
        rows = _finalize_codex_models(
            ["gpt-6.3-astra", "gpt-5.6-astra"], {"gpt-6.3-astra": (400_000, 872_000)}
        )
        assert "gpt-6.3-astra-persistent" in rows, rows
        # the persistent row carries its own 872K switch target
        assert "gpt-6.3-astra-persistent-900k" in rows, rows
        # and it comes from the BASE slug's window, not an alias lookup
        assert rows.index("gpt-6.3-astra-persistent") < rows.index("gpt-6.3-astra-persistent-900k")
        assert not any(r.endswith("-persistent") for r in rows if "5.6" in r)


class TestNoVariantOfVariant:
    """Only BASE rows get a persistent sibling (2026-12-12: the picker listed
    `gpt-6.3-astra-900k-persistent` and `…-persistent-900k-persistent`)."""

    def test_context_and_fast_variants_get_no_persistent_sibling(self, monkeypatch):
        from hermes_cli.codex_models import _add_persistent_variants

        monkeypatch.setattr(cp, "supports_persistent", lambda m: True)
        rows = _add_persistent_variants(["gpt-6.3-astra", "gpt-6.3-astra-900k", "gpt-6.3-astra-fast"])
        assert rows == ["gpt-6.3-astra", "gpt-6.3-astra-persistent", "gpt-6.3-astra-900k", "gpt-6.3-astra-fast"]

    def test_finalize_is_idempotent_and_never_chains_suffixes(self, monkeypatch):
        from hermes_cli.codex_models import _finalize_codex_models

        monkeypatch.setattr(cp, "supports_persistent", lambda m: True)
        windows = {"gpt-6.3-astra": (400_000, 872_000)}
        once = _finalize_codex_models(["gpt-6.3-astra", "gpt-6.3-astra-900k"], windows)
        assert once == _finalize_codex_models(once, windows)
        for row in once:
            assert "-900k-persistent" not in row and "-persistent-900k-persistent" not in row, once
        assert "gpt-6.3-astra-persistent-900k" in once      # the row's 872K switch target


class TestApiRoute:
    """api.openai.com implements the mode SERVER-side: experimental reasoning + hosted clock."""

    def _kw(self, base_url: str, is_codex: bool):
        from agent.transports.codex import ResponsesApiTransport

        return ResponsesApiTransport().build_kwargs(
            model="gpt-6.3-astra-persistent",
            messages=[{"role": "system", "content": "BASE"}, {"role": "user", "content": "hi"}],
            tools=None,
            provider="openai" if not is_codex else "openai-codex",
            base_url=base_url,
            is_codex_backend=is_codex,
            session_id="s",
            cache_scope_id="s",
            reasoning_config={"enabled": True, "effort": "medium"},
            instructions="BASE",
        )

    def test_api_route_sends_the_experimental_block_and_clock(self):
        kw = self._kw("https://api.openai.com/v1", False)
        assert kw["model"] == "gpt-6.3-astra"
        assert kw["reasoning"]["experimental"]["persistent"]["deadline"] == "24h"
        assert "effort" not in kw["reasoning"]
        assert any(t.get("type") == "clock" for t in kw.get("tools") or [])
        import json

        assert "<persistent_mode>" not in json.dumps(kw)   # no client-side blocks here

    def test_codex_route_keeps_the_client_contract(self):
        import json

        kw = self._kw("https://chatgpt.com/backend-api/codex", True)
        assert kw["reasoning"]["effort"] == "disabled"
        assert "<persistent_mode>" in json.dumps(kw)

    def test_a_custom_relay_is_left_alone(self):
        import json

        kw = self._kw("https://relay.example.com/v1", False)
        # neither mechanism: the mode is not claimed where the route cannot honour it
        assert "experimental" not in json.dumps(kw.get("reasoning") or {})
        assert "<persistent_mode>" not in json.dumps(kw)


class TestCacheOnlyLookup:
    """`supports_persistent` runs once per model while the picker builds its list, so a cache miss
    must never touch the network (2026-12-18: the picker stalled for minutes)."""

    def test_cache_miss_does_not_fetch(self, monkeypatch):
        calls = []
        monkeypatch.setattr(cp, "refresh_catalog", lambda **kw: calls.append(1) or 0)
        assert cp.catalog_entry("some-unknown-model") is None
        assert cp.supports_persistent("some-unknown-model") is False
        assert calls == []

    def test_request_path_may_fetch_once(self, monkeypatch):
        calls = []
        monkeypatch.setattr(cp, "refresh_catalog", lambda **kw: calls.append(1) or 0)
        assert cp.instructions_for("some-unknown-model", "s", requested_effort="persistent") is None
        assert len(calls) == 1
