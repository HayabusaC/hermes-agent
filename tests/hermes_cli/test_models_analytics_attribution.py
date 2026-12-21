"""Models analytics must attribute usage per API call, not per session (#71778).

The ``sessions`` row keeps only the final ``(model, billing_provider)`` pair of a
session. Aggregating the Models page from it attributed every token of a
session that switched models/providers mid-run (manually via ``/model`` or
silently via a fallback chain) to that single last pair, producing impossible
pairs on the dashboard. ``session_model_usage`` records each API call with the
route active at call time and is the correct source — the same one Insights
(``_compute_model_breakdown``) reads. Tool calls are session-level data and must
stay summed from ``sessions`` rather than being zeroed by the source switch.
"""

import time

import pytest

from hermes_cli.web_routers import analytics as web_server
from persistence.conversation.usage import BillingRoute, TokenCounts, UsageDelta
from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_holder import raw_holder
from tests.fixtures.storage_seed import seed_messages, seed_session


@pytest.fixture
def db(tmp_path):
    with open_persistence(profile_scope(home=tmp_path)) as store:
        yield store


@pytest.fixture
def models(monkeypatch, tmp_path):
    """Run _get_models_analytics against the test DB."""
    from hermes_cli.web_server_sessions import _open_session_db_at_path

    monkeypatch.setattr(
        web_server,
        "_open_session_db_for_profile",
        lambda profile, read_only=True: _open_session_db_at_path(tmp_path / "state.db", read_only=True),
    )
    return lambda: web_server._get_models_analytics(days=30)


def _touch(db, session_id, model, provider, *, input_tokens, output_tokens, api_calls=1):
    """Record one main-loop API call's delta on the route active at call time."""
    db.usage.queue_usage(session_id, UsageDelta(
        tokens=TokenCounts(input_tokens=input_tokens, output_tokens=output_tokens),
        route=BillingRoute(model=model, billing_provider=provider), api_call_count=api_calls,
    ))
    db.usage.flush_usage()


def _by_pair(result):
    return {(m["model"], m["provider"]): m for m in result["models"]}


def test_session_switching_providers_yields_separated_rows(db, models):
    """One session, two routes: both pairs appear with their own tokens (#71778)."""
    seed_session(db, "s1", "cli", model="gpt-5.6-sol")
    _touch(db, "s1", "gpt-5.6-sol", "openai-codex", input_tokens=30_000, output_tokens=1_000)
    _touch(db, "s1", "anthropic/claude-opus-5", "nous", input_tokens=31_000, output_tokens=2_000)
    # The sessions row keeps only the final pair — the old misattribution source.
    raw_holder(db)._execute_write(lambda conn: conn.execute(
        "UPDATE sessions SET model = ?, billing_provider = ? WHERE id = ?",
        ("anthropic/claude-opus-5", "nous", "s1"),
    ))

    result = models()
    pairs = _by_pair(result)

    assert ("gpt-5.6-sol", "openai-codex") in pairs, "first-phase route must stay visible"
    assert ("anthropic/claude-opus-5", "nous") in pairs, "second-phase route must stay visible"
    # Tokens split per route, not all lumped on the final pair.
    assert pairs[("gpt-5.6-sol", "openai-codex")]["input_tokens"] == 30_000
    assert pairs[("anthropic/claude-opus-5", "nous")]["input_tokens"] == 31_000
    # A session counted once per pair it actually used, never COUNT(*)-inflated.
    assert pairs[("gpt-5.6-sol", "openai-codex")]["sessions"] == 1
    assert pairs[("anthropic/claude-opus-5", "nous")]["sessions"] == 1


def test_phantom_pair_never_appears_for_switched_session(db, models):
    """The sessions-only pair (model of phase 1, provider of phase 2) must not exist."""
    seed_session(db, "s1", "cli", model="gpt-5.6-sol")
    _touch(db, "s1", "gpt-5.6-sol", "openai-codex", input_tokens=100, output_tokens=10)
    _touch(db, "s1", "deepseek-v4-pro", "deepseek", input_tokens=200, output_tokens=20)
    # Fallback chains rewrite the sessions row without any user action (#71778 comment).
    raw_holder(db)._execute_write(lambda conn: conn.execute(
        "UPDATE sessions SET model = ?, billing_provider = ? WHERE id = ?",
        ("gpt-5.6-sol", "deepseek", "s1"),
    ))

    pairs = _by_pair(models())
    assert ("gpt-5.6-sol", "deepseek") not in pairs
    assert set(pairs) == {("gpt-5.6-sol", "openai-codex"), ("deepseek-v4-pro", "deepseek")}


def test_tool_calls_survive_the_source_switch(db, models):
    """Tool calls stay summed from sessions; the query switch must not zero them."""
    seed_session(db, "s1", "cli", model="gpt-5.6-sol")
    _touch(db, "s1", "gpt-5.6-sol", "openai-codex", input_tokens=100, output_tokens=10)
    seed_messages(db, "s1", {"role": "assistant", "content": "running", "tool_calls": [{"name": "terminal", "arguments": {}}]},
                  {"role": "tool", "content": "result"},
                  {"role": "assistant", "content": "done", "tool_calls": [{"name": "read_file", "arguments": {}}]},
                  {"role": "tool", "content": "result"})

    row = _by_pair(models())[("gpt-5.6-sol", "openai-codex")]
    assert row["tool_calls"] == 2


def test_fallback_provider_session_attributed_to_actual_route(db, models):
    """Aux rows are folded onto the main card without duplicating it (#23270, #89631)."""
    seed_session(db, "s1", "cli", model="gpt-5.6-sol")
    _touch(db, "s1", "gpt-5.6-sol", "openai-codex", input_tokens=100, output_tokens=10)
    db.usage.record_auxiliary_usage(
        "s1", "vision", model="gemini-3-flash", billing_provider="gemini",
        tokens=TokenCounts(input_tokens=500, output_tokens=50),
    )

    result = models()
    pairs = _by_pair(result)
    assert pairs[("gpt-5.6-sol", "openai-codex")]["input_tokens"] == 100
    assert pairs[("gemini-3-flash", "gemini")]["input_tokens"] == 500
    # Aux usage happened inside an already-counted session: the main card's
    # session count is not inflated by the aux row.
    assert pairs[("gpt-5.6-sol", "openai-codex")]["sessions"] == 1


def test_db_without_session_model_usage_falls_back_to_sessions(db, models):
    """Pre-v17 DBs (no session_model_usage) still render the Models page."""
    seed_session(db, "s1", "cli", model="gpt-5.6-sol")
    _touch(db, "s1", "gpt-5.6-sol", "openai-codex", input_tokens=100, output_tokens=10)
    seed_messages(db, "s1", {"role": "assistant", "content": "running", "tool_calls": [{"name": "terminal", "arguments": {}}]},
                  {"role": "tool", "content": "result"})
    raw_holder(db)._execute_write(lambda conn: conn.execute("DROP TABLE session_model_usage"))

    row = _by_pair(models())[("gpt-5.6-sol", "openai-codex")]
    assert row["input_tokens"] == 100
    assert row["tool_calls"] == 1


def test_window_excludes_old_sessions(db, models):
    """Sessions whose per-call activity sits outside the window are excluded."""
    seed_session(db, "s1", "cli", model="gpt-5.6-sol")
    _touch(db, "s1", "gpt-5.6-sol", "openai-codex", input_tokens=100, output_tokens=10)
    old_ts = time.time() - 90 * 86400
    raw_holder(db)._execute_write(lambda conn: (
        conn.execute("UPDATE sessions SET started_at = ?, last_activity_at = ? WHERE id = ?", (old_ts, old_ts, "s1")),
        conn.execute("UPDATE session_model_usage SET first_seen = ?, last_seen = ? WHERE session_id = ?", (old_ts, old_ts, "s1")),
    ))

    assert models()["models"] == []


def test_long_lived_session_keeps_in_window_routes_and_excludes_older_ones(db, models):
    """A session started >30d ago still active today shows only its in-window routes and costs."""
    now = time.time()
    old_ts = now - 60 * 86400
    seed_session(db, "s-long", "desktop", model="gpt-6.3-astra-900k")
    db.usage.queue_usage("s-long", UsageDelta(
        tokens=TokenCounts(input_tokens=50_000, output_tokens=5_000),
        estimated_cost_usd=2.0, actual_cost_usd=1.8, cost_status="actual",
        route=BillingRoute(model="hepai/deepseek-v4.1-flash", billing_provider="hepai"),
        api_call_count=10,
    ))
    db.usage.queue_usage("s-long", UsageDelta(
        tokens=TokenCounts(input_tokens=1_000, output_tokens=200),
        estimated_cost_usd=5.0, actual_cost_usd=0.0, cost_status="included",
        route=BillingRoute(model="gpt-6.3-astra-900k", billing_provider="openai-codex"),
        api_call_count=3,
    ))
    db.usage.flush_usage()
    old_m = seed_messages(db, "s-long", {"role": "tool", "content": "old", "tool_name": "terminal"})[0]
    new_m = seed_messages(db, "s-long", {"role": "tool", "content": "new", "tool_name": "read_file"})[0]
    raw_holder(db)._execute_write(lambda conn: (
        conn.execute(
            "UPDATE sessions SET started_at = ?, last_activity_at = ?, model = ?, billing_provider = ? WHERE id = ?",
            (old_ts, now - 60, "gpt-6.3-astra-900k", "openai-codex", "s-long"),
        ),
        conn.execute(
            "UPDATE session_model_usage SET first_seen = ?, last_seen = ? WHERE model = 'hepai/deepseek-v4.1-flash'",
            (old_ts, old_ts),
        ),
        conn.execute("UPDATE messages SET timestamp = ? WHERE id = ?", (old_ts, old_m)),
        conn.execute("UPDATE messages SET timestamp = ? WHERE id = ?", (now - 60, new_m)),
    ))

    result = models()
    pairs = _by_pair(result)
    assert set(pairs) == {("gpt-6.3-astra-900k", "openai-codex")}
    row = pairs[("gpt-6.3-astra-900k", "openai-codex")]
    assert row["input_tokens"] == 1_000
    assert row["output_tokens"] == 200
    assert row["estimated_cost"] == pytest.approx(5.0)
    assert row["actual_cost"] == pytest.approx(0.0)
    assert row["tool_calls"] == 1
    assert result["totals"]["total_input"] == 1_000
    assert result["totals"]["total_estimated_cost"] == pytest.approx(5.0)
    assert result["totals"]["total_actual_cost"] == pytest.approx(0.0)
