"""``ProviderProfile.aux_route``: a main provider that cannot serve side tasks hands them over.

AGY over ACP spends one full agent turn per auxiliary call and would be asked to approve its own
pending tool call, so its profile declares ``aux_route={"provider": "gemini", "model": ...}``.
These tests pin the two halves of that contract:

* a provider that declares nothing keeps the old behaviour byte-identical (aux follows main);
* a provider that declares a route is substituted for every ``auto`` auxiliary task;
* an explicit ``auxiliary.<task>`` pin still wins, because that path never reaches the seam.
"""

from types import SimpleNamespace

import pytest

from agent import auxiliary_client as ac


def _stub_profile(monkeypatch, route):
    monkeypatch.setattr("providers.get_provider_profile", lambda _name: SimpleNamespace(aux_route=route))


def test_undeclared_provider_keeps_main_route(monkeypatch):
    _stub_profile(monkeypatch, None)
    runtime = {"provider": "hepai", "model": "hepai/deepseek-v4.1-flash", "base_url": "https://aiapi.ihep.ac.cn/apiv2/"}
    provider, model, base_url, api_key, api_mode = ac._main_route_target(runtime, "approval")
    assert (provider, model, base_url, api_key, api_mode) == (
        "hepai", "hepai/deepseek-v4.1-flash", "https://aiapi.ihep.ac.cn/apiv2/", "", "",
    )


def test_declared_route_replaces_main_route(monkeypatch):
    _stub_profile(monkeypatch, {"provider": "gemini", "model": "gemini-3.5-flash-lite"})
    runtime = {"provider": "antigravity-acp", "model": "gemini-4-argon-high", "base_url": "acp://antigravity",
               "api_key": "token", "api_mode": "chat_completions"}
    for task in ("approval", "title_generation", "compression"):
        provider, model, base_url, api_key, api_mode = ac._main_route_target(runtime, task)
        assert (provider, model) == ("gemini", "gemini-3.5-flash-lite"), task
        # The ACP endpoint and its credential must not travel with the substituted route.
        assert (base_url, api_key, api_mode) == ("", None, ""), task


@pytest.mark.parametrize("route", [
    None, {}, {"provider": ""}, {"provider": "gemini"}, {"model": "gemini-3.5-flash-lite"},
    {"provider": "auto", "model": "x"}, {"provider": "main", "model": "x"},
    {"provider": "antigravity-acp", "model": "gemini-4-argon-high"},
])
def test_incomplete_or_self_referential_route_is_ignored(monkeypatch, route):
    _stub_profile(monkeypatch, route)
    assert ac._provider_aux_route("antigravity-acp") is None


def test_auto_sentinel_never_consults_profiles(monkeypatch):
    monkeypatch.setattr("providers.get_provider_profile", lambda _name: pytest.fail("profile must not be read"))
    assert ac._provider_aux_route("auto") is None
    assert ac._provider_aux_route("") is None


def test_task_specific_route_applies_only_to_its_task(monkeypatch):
    profile = SimpleNamespace(
        aux_route=None, aux_routes={"approval": {"provider": "52ai", "model": "codex-auto-review"}},
    )
    monkeypatch.setattr("providers.get_provider_profile", lambda _name: profile)
    assert ac._provider_aux_route("52ai", "approval") == ("52ai", "codex-auto-review")
    assert ac._provider_aux_route("52ai", "title_generation") is None


def test_named_custom_provider_config_aux_routes(monkeypatch):
    monkeypatch.setattr(
        "providers.get_provider_profile", lambda _name: SimpleNamespace(aux_route=None, aux_routes=None),
    )
    cfg = {"providers": {"52ai": {"aux_routes": {"approval": {"provider": "52ai", "model": "codex-auto-review"}}}}}
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: cfg)
    assert ac._provider_aux_route("52ai", "approval") == ("52ai", "codex-auto-review")
    assert ac._provider_aux_route("custom:52ai", "approval") == ("52ai", "codex-auto-review")
    assert ac._provider_aux_route("52ai", "vision") is None
