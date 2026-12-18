"""``display.sort_models``: picker rows list every provider's models in one sorted order."""

from hermes_cli import model_switch_providers as msp


def test_natural_sort_key_orders_case_insensitively_and_numerically():
    ids = ["Qwen3.8-Flash", "gpt-10", "gpt-2", "DeepSeek-V4", "gpt-2-mini"]
    assert sorted(ids, key=msp.natural_model_sort_key) == [
        "DeepSeek-V4",
        "gpt-2",
        "gpt-2-mini",
        "gpt-10",
        "Qwen3.8-Flash",
    ]


def test_picker_rows_sorted_when_enabled(monkeypatch):
    monkeypatch.setattr(msp, "_picker_models_sort_enabled", lambda: True)
    rows = [
        {"slug": "a", "is_current": False, "total_models": 3, "models": ["z-model", "b-model", "a-model"]},
        {"slug": "b", "is_current": False, "total_models": 0, "models": []},
    ]

    out = msp._finalize_picker_rows(rows, {}, "")

    by_slug = {r["slug"]: r for r in out}
    assert by_slug["a"]["models"] == ["a-model", "b-model", "z-model"]
    assert by_slug["b"]["models"] == []


def test_sorted_row_keeps_an_off_catalog_current_model_first(monkeypatch):
    monkeypatch.setattr(msp, "_picker_models_sort_enabled", lambda: True)
    rows = [{"slug": "a", "is_current": True, "total_models": 2, "models": ["z-model", "b-model"]}]

    out = msp._finalize_picker_rows(rows, {}, "a-model")

    assert out[0]["models"] == ["a-model", "b-model", "z-model"]


def test_picker_rows_keep_catalog_order_by_default(monkeypatch):
    monkeypatch.setattr(msp, "_picker_models_sort_enabled", lambda: False)
    rows = [{"slug": "a", "is_current": False, "total_models": 2, "models": ["z-model", "a-model"]}]

    out = msp._finalize_picker_rows(rows, {}, "")

    assert out[0]["models"] == ["z-model", "a-model"]
