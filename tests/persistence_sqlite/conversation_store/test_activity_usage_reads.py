"""The fork's activity-windowed dashboard reads (``activity_*``, see persistence/conversation/usage.py).

Upstream's dashboard reads window on ``sessions.started_at``. This fork's panel windows on the
per-call usage rows' own ``last_seen`` instead: a conversation opened days ago that is still
spending belongs in "today", and a session that switched models must attribute each call (and its
billed cost) to the route that ran — the ``sessions`` row keeps one lifetime token total and only
the session's CURRENT (model, provider), so grouping it by model charged the whole history (and the
earlier provider's billed cost) to whichever model ran last. These cases pin that behaviour on the
SQLite store.
"""
import time

import pytest

from persistence.sqlite._holder import StoreHolder
from persistence.sqlite.conversation._store.sessions import create_session
from persistence.sqlite.conversation._store.usage import record_auxiliary_usage, update_token_counts
from persistence_assembly import open_persistence_reader

HOUR = 3600.0
DAY = 86400.0


@pytest.fixture
def store(tmp_path):
    """A store whose sessions started 2-3 days ago but whose calls were written within the last
    hours: one session switched from a billed provider to a subscription model, one was settled by
    invoice, one older call row sits outside the window, and one aux call sits inside it."""
    holder = StoreHolder(tmp_path / "state.db")
    now = time.time()
    # s-unsettled: hepai model (estimated $1.0) → subscription model (openai-codex, $0). The session
    # row ends on the subscription route with the COMBINED counters — the shape that used to bill
    # the whole history to the model that ran last.
    create_session(holder, "s-unsettled", source="cli")
    update_token_counts(holder, "s-unsettled", input_tokens=1000, output_tokens=100, model="hepai-model",
                        billing_provider="hepai", estimated_cost_usd=1.0, api_call_count=1)
    update_token_counts(holder, "s-unsettled", input_tokens=200, output_tokens=20, model="gpt-sub",
                        billing_provider="openai-codex", estimated_cost_usd=0.0, cost_status="included",
                        api_call_count=1)
    # A settled session whose provider reported an actual charge ($0.8 over a $0.5 estimate).
    create_session(holder, "s-settled", source="cli")
    update_token_counts(holder, "s-settled", input_tokens=500, output_tokens=50, model="main-model",
                        billing_provider="nous", estimated_cost_usd=0.5, actual_cost_usd=0.8,
                        cost_status="actual", api_call_count=1)
    # An older call row of an old route, written 3 days ago: outside the 1-day window even though
    # its session is active today (the sessions row's lifetime counters still include it).
    update_token_counts(holder, "s-settled", input_tokens=7000, output_tokens=700, model="old-model",
                        billing_provider="old", estimated_cost_usd=9.0, api_call_count=1)
    record_auxiliary_usage(holder, "s-unsettled", "compression", model="main-model",
                           billing_provider="nous", input_tokens=200, output_tokens=20,
                           estimated_cost_usd=0.2)
    with holder._lock:
        # A mid-session /model switch rewrites the sessions row's route (update_session_model); the
        # token counters and any billed cost accumulated on that row stay put.
        holder._conn.execute("UPDATE sessions SET started_at = ?, last_activity_at = ?, model = ?, "
                             "billing_provider = ? WHERE id = ?",
                             (now - 3 * DAY, now - HOUR, "gpt-sub", "openai-codex", "s-unsettled"))
        holder._conn.execute("UPDATE sessions SET started_at = ?, last_activity_at = ? WHERE id = ?",
                             (now - 2 * DAY, now - 2 * HOUR, "s-settled"))
        holder._conn.execute("UPDATE session_model_usage SET first_seen = ?, last_seen = ? "
                             "WHERE model = 'old-model'", (now - 3 * DAY, now - 3 * DAY))
        holder._conn.commit()
    with open_persistence_reader(holder.db_path) as opened:
        yield opened


def _cutoff() -> float:
    """The panel's 1-day view: neither seeded session started inside it."""
    return time.time() - DAY


def test_activity_daily_usage_buckets_on_usage_row_last_seen(store):
    cutoff = _cutoff()
    day = time.strftime("%Y-%m-%d", time.localtime())
    rows = store.usage_analytics.activity_daily_usage(active_after=cutoff)
    # 1000 + 200 + 500 + 200 (aux); the 3-day-old 7000-token row is out of the window.
    assert [(r["day"], r["sessions"], r["input_tokens"]) for r in rows] == [(day, 2, 1900)]
    # The same window on upstream's started_at read drops both sessions: neither started today.
    assert store.usage_analytics.daily_usage(started_after=cutoff) == []


def test_activity_totals_apply_the_invoice_first_cost(store):
    cutoff = _cutoff()
    totals = store.usage_analytics.activity_call_usage_totals(active_after=cutoff)
    assert totals["total_sessions"] == 2
    assert totals["total_input"] == 1900
    assert totals["total_estimated_cost"] == pytest.approx(1.7)  # 1.0 + 0.0 + 0.5 + 0.2 aux
    assert totals["total_actual_cost"] == pytest.approx(0.8)
    # A settled row contributes its invoice, never its estimate too: 1.0 + 0.0 + 0.8 + 0.2 aux.
    assert totals["total_cost"] == pytest.approx(2.0)
    assert "total_cost" not in store.usage_analytics.session_usage_totals(started_after=cutoff)


def test_activity_by_model_attributes_each_route_not_the_session_final_model(store):
    rows = store.usage_analytics.activity_call_usage_by_model(active_after=_cutoff())
    assert [(r["model"], r["provider"], r["input_tokens"], r["cost"]) for r in rows] == [
        ("hepai-model", "hepai", 1000, pytest.approx(1.0)),
        ("main-model", "nous", 500, pytest.approx(0.8)),
        ("gpt-sub", "openai-codex", 200, pytest.approx(0.0)),
    ]
    # The sessions row still carries the whole session (both routes + the out-of-window call) on
    # its final model; that is exactly what the read must NOT use for per-model attribution.
    sessions = {r["id"]: r for r in store.usage_analytics.insight_sessions(started_since=0)}
    assert sessions["s-unsettled"]["model"] == "gpt-sub"
    assert sessions["s-unsettled"]["input_tokens"] == 1200
    assert sessions["s-settled"]["input_tokens"] == 7500


def test_activity_aux_rows_window_on_their_own_last_seen(store):
    cutoff = _cutoff()
    rows = store.usage_analytics.activity_auxiliary_usage_by_model_task(active_after=cutoff)
    assert [(r["model"], r["task"], r["input_tokens"]) for r in rows] == [("main-model", "compression", 200)]
    # The aux call sits in a session that started three days ago, so upstream's started_at window
    # never sees it even though it was billed an hour ago.
    assert store.usage_analytics.auxiliary_usage_by_model_task(started_after=cutoff) == []


def test_activity_by_route_and_tool_calls_window_on_activity(tmp_path):
    """Models analytics reads window per-call routes on ``last_seen`` and carry-over tool calls on ``messages.timestamp``."""
    from persistence.sqlite.conversation._store.messages import append_message

    holder = StoreHolder(tmp_path / "state.db")
    now = time.time()
    create_session(holder, "s-long", source="desktop", model="gpt-new")
    update_token_counts(holder, "s-long", input_tokens=5000, output_tokens=500, model="old-model",
                        billing_provider="hepai", estimated_cost_usd=2.0, actual_cost_usd=1.8, api_call_count=2)
    update_token_counts(holder, "s-long", input_tokens=1000, output_tokens=100, model="gpt-new",
                        billing_provider="openai-codex", estimated_cost_usd=4.0, actual_cost_usd=0.0,
                        cost_status="included", api_call_count=1)
    old_id = append_message(holder, "s-long", role="tool", content="old", tool_name="old_tool")
    new_id = append_message(holder, "s-long", role="tool", content="new", tool_name="new_tool")
    with holder._lock:
        holder._conn.execute(
            "UPDATE sessions SET started_at = ?, last_activity_at = ?, model = ?, billing_provider = ? WHERE id = ?",
            (now - 45 * DAY, now - HOUR, "gpt-new", "openai-codex", "s-long"),
        )
        holder._conn.execute(
            "UPDATE session_model_usage SET first_seen = ?, last_seen = ? WHERE model = 'old-model'",
            (now - 45 * DAY, now - 45 * DAY),
        )
        holder._conn.execute("UPDATE messages SET timestamp = ? WHERE id = ?", (now - 45 * DAY, old_id))
        holder._conn.execute("UPDATE messages SET timestamp = ? WHERE id = ?", (now - HOUR, new_id))
        holder._conn.commit()

    cutoff = now - 30 * DAY
    with open_persistence_reader(holder.db_path) as opened:
        routes = opened.usage_analytics.activity_call_usage_by_route(active_after=cutoff)
        assert [(r["model"], r["billing_provider"], r["input_tokens"], r["estimated_cost"]) for r in routes] == [
            ("gpt-new", "openai-codex", 1000, pytest.approx(4.0)),
        ]
        tools = opened.usage_analytics.activity_session_tool_calls_by_route(active_after=cutoff)
        assert [(r["model"], r["billing_provider"], r["tool_calls"]) for r in tools] == [
            ("gpt-new", "openai-codex", 1),
        ]
        # Activity-windowed insights reads pick up the carry-over session and only its in-window rows.
        ins_sessions = opened.usage_analytics.activity_insight_sessions(active_since=cutoff)
        assert [s["id"] for s in ins_sessions] == ["s-long"]
        ins_usage = opened.usage_analytics.activity_insight_model_usage(active_since=cutoff)
        assert [u["model"] for u in ins_usage] == ["gpt-new"]
        ins_tools = opened.usage_analytics.activity_insight_tool_result_counts(active_since=cutoff)
        assert [(t["tool_name"], t["count"]) for t in ins_tools] == [("new_tool", 1)]
        ins_msgs = opened.usage_analytics.activity_insight_message_stats(active_since=cutoff)
        assert ins_msgs["total_messages"] == 1
