"""``display.sort_models``: picker rows list every provider's models newest-first."""

from hermes_cli import model_switch_providers as msp


def test_newest_versions_lead_numerically():
    ids = ["gpt-6-sol", "gpt-6.1-sol", "gpt-2", "gpt-6.2-sol", "gpt-10.0"]
    assert sorted(ids, key=msp.recency_model_sort_key) == [
        "gpt-10.0",
        "gpt-6.2-sol",
        "gpt-6.1-sol",
        "gpt-6-sol",
        "gpt-2",
    ]


def test_families_group_and_higher_versions_lead():
    ids = [
        "claude-opus-4-8",
        "claude-opus-5",
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-opus-4-5-20251001",
    ]
    assert sorted(ids, key=msp.recency_model_sort_key) == [
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-opus-4-5-20251001",
        "claude-sonnet-5-5",
    ]


def test_dated_snapshots_trail_the_undated_id_newest_first():
    ids = ["claude-haiku-4-5-20250929", "claude-haiku-4-5", "claude-haiku-4-5-20251001"]
    assert sorted(ids, key=msp.recency_model_sort_key) == [
        "claude-haiku-4-5",
        "claude-haiku-4-5-20251001",
        "claude-haiku-4-5-20250929",
    ]


def test_variant_numbers_are_not_versions():
    ids = ["gpt-6.3-astra-900k", "gpt-6.3-astra", "gpt-6.4"]
    assert sorted(ids, key=msp.recency_model_sort_key) == [
        "gpt-6.4",
        "gpt-6.3-astra",
        "gpt-6.3-astra-900k",
    ]


def test_picker_rows_sorted_when_enabled(monkeypatch):
    monkeypatch.setattr(msp, "_picker_models_sort_enabled", lambda: True)
    rows = [
        {"slug": "a", "is_current": False, "total_models": 3, "models": ["gpt-6-old", "gpt-7-new", "gpt-6.2-mid"]},
        {"slug": "b", "is_current": False, "total_models": 0, "models": []},
    ]

    out = msp._finalize_picker_rows(rows, {}, "")

    by_slug = {r["slug"]: r for r in out}
    assert by_slug["a"]["models"] == ["gpt-7-new", "gpt-6.2-mid", "gpt-6-old"]
    assert by_slug["b"]["models"] == []


def test_sorted_row_keeps_an_off_catalog_current_model_first(monkeypatch):
    monkeypatch.setattr(msp, "_picker_models_sort_enabled", lambda: True)
    rows = [{"slug": "a", "is_current": True, "total_models": 2, "models": ["gpt-2-old", "gpt-7-new"]}]

    out = msp._finalize_picker_rows(rows, {}, "gpt-5-custom")

    assert out[0]["models"] == ["gpt-5-custom", "gpt-7-new", "gpt-2-old"]


def test_picker_rows_keep_catalog_order_by_default(monkeypatch):
    monkeypatch.setattr(msp, "_picker_models_sort_enabled", lambda: False)
    rows = [{"slug": "a", "is_current": False, "total_models": 2, "models": ["gpt-2-old", "gpt-7-new"]}]

    out = msp._finalize_picker_rows(rows, {}, "")

    assert out[0]["models"] == ["gpt-2-old", "gpt-7-new"]
