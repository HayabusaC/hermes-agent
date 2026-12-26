"""Session listing rows carry the usage ledger's resolved cost (fork).

The ``sessions`` row's ``estimated_cost_usd``/``actual_cost_usd`` are a main-loop slice on the
session's final route: clients render ``actual || estimated``, so a session that switched models
(or used aux models) showed only one side. Listing rows now resolve cost from the per-call
``session_model_usage`` rows invoice-first, aux tasks included.
"""
import pytest

from persistence.sqlite._holder import StoreHolder
from persistence.sqlite.conversation._store.portability import get_session_rich_row
from persistence.sqlite.conversation._store.sessions import create_session, list_sessions_rich
from persistence.sqlite.conversation._store.usage import (
    record_auxiliary_usage, update_token_counts, usage_totals,
)


@pytest.fixture
def holder(tmp_path):
    return StoreHolder(tmp_path / "state.db")


def test_listing_cost_resolves_the_ledger_invoice_first(holder):
    create_session(holder, "s-mixed", source="cli")
    # A provider-billed call settled at 0.8 over a 1.0 estimate.
    update_token_counts(holder, "s-mixed", input_tokens=1000, output_tokens=100, model="hepai-model",
                        billing_provider="hepai", estimated_cost_usd=1.0, actual_cost_usd=0.8,
                        cost_status="actual", api_call_count=1)
    # After a /model switch: a subscription model at its list-price estimate.
    update_token_counts(holder, "s-mixed", input_tokens=200, output_tokens=20, model="gpt",
                        billing_provider="openai-codex", estimated_cost_usd=2.0,
                        cost_status="included", api_call_count=1)
    record_auxiliary_usage(holder, "s-mixed", "background_review", model="gpt",
                           billing_provider="openai-codex", input_tokens=100, output_tokens=10,
                           estimated_cost_usd=0.5)
    with holder._lock:
        holder._conn.execute("UPDATE sessions SET model = 'gpt', billing_provider = 'openai-codex' "
                             "WHERE id = 's-mixed'")
        holder._conn.commit()

    row = next(r for r in list_sessions_rich(holder, limit=10) if r["id"] == "s-mixed")
    # All three rows count: billed 0.8 + included 2.0 + aux 0.5 (never the billed row's estimate too).
    assert row["estimated_cost_usd"] == pytest.approx(3.3)
    assert row["actual_cost_usd"] is None
    assert get_session_rich_row(holder, "s-mixed")["estimated_cost_usd"] == pytest.approx(3.3)
    assert usage_totals(holder, min_message_count=0)["cost_usd"] == pytest.approx(3.3)


def test_listing_keeps_the_stored_cost_without_usage_rows(holder):
    create_session(holder, "s-legacy", source="cli")
    with holder._lock:
        holder._conn.execute("UPDATE sessions SET estimated_cost_usd = 3.0, actual_cost_usd = 1.0 "
                             "WHERE id = 's-legacy'")
        holder._conn.commit()
    row = next(r for r in list_sessions_rich(holder, limit=10) if r["id"] == "s-legacy")
    assert row["estimated_cost_usd"] == pytest.approx(3.0)
    assert row["actual_cost_usd"] == pytest.approx(1.0)
