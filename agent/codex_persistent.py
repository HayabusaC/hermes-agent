"""Codex persistent mode — the CLIENT half of the contract.

The ChatGPT-auth Codex endpoint implements no persistent reasoning of its own: it rejects
``reasoning.effort="persistent"``, ``background: true`` and every form of a hosted ``clock`` tool.
The official client (codex-rs) therefore drives the mode itself, and this module is the same three
pieces for Hermes:

* the catalog's ``model_messages.persistent_instructions`` (rendered inside ``<persistent_mode>``)
  and ``model_messages.persistent_turn_budget`` (``instructions`` + a ``{{ deadline }}`` template)
  are appended to the request's ``instructions``;
* ``reasoning`` is omitted entirely — the level is a client-side mode, never a wire effort;
* the deadline is bookkept here: turn start + ``budget_seconds``, renewed on the first request at
  least ``refresh_interval_seconds`` after the start or the last renewal (codex-rs
  ``PersistentTurnBudget::effective_refresh_interval_seconds``).

One deliberate adaptation: codex-rs exposes its own ``clock.curr_time`` tool, but this wire only
accepts flat tool names (``^[a-zA-Z0-9_-]+$``) and has no namespace field, so the catalog text's
``clock.curr_time`` mention is rewritten to the shell call Hermes already has. Nothing else in the
text is changed — it is the vendor's wording, not ours.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

#: The catalog level that selects the mode (never sent as ``reasoning.effort``).
PERSISTENT_LEVEL = "persistent"

#: Picker alias: ``gpt-6.3-astra-persistent`` is its own row (a mode is not a rung of the ladder),
#: stripped before the wire.
PERSISTENT_MODEL_SUFFIX = "-persistent"

#: What the catalog's ``clock.curr_time`` mention becomes on this wire: our own tool of that shape
#: (tools/persistent_mode_tools.py), not a shell round trip.
CLOCK_HINT = "the `clock_curr_time` tool"
#: How this harness waits between checks — the in-turn waiter, capped at 600s per call like the shell
#: it replaces, so a long watch is a repeat call rather than one blocking one.
WAIT_HINT = "the `sleep_seconds` tool (at most 600 seconds per call; call it again to wait longer)"
#: Interim updates need no extra tool here: assistant text streams to the user as it is produced.
ASYNC_HINT = "(your own text: it streams to the user as you write it — no separate tool)"

_DEFAULT_BUDGET_SECONDS = 86_400
_DEFAULT_DEADLINE_TEMPLATE = "The task deadline is {{ deadline }}."

#: ``scope -> (turn_index, turn_start_epoch, last_renew_epoch)`` — deadline bookkeeping per scope.
_DEADLINES: dict[str, tuple[int, float, float]] = {}

#: ``bare slug -> advertises the persistent level`` (the catalog is a file read; don't repeat it).
_SUPPORT_CACHE: dict[str, bool] = {}


def _cache_path() -> Path:
    root = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    return root / "cache" / "codex_model_catalog.json"


def _load_cache() -> dict:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cache(data: dict) -> None:
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        logger.debug("persistent: could not persist the codex catalog cache", exc_info=True)


#: ``epoch`` of the last fetch attempt; a failed/slow attempt is not retried on every request.
_LAST_FETCH_ATTEMPT = 0.0
_FETCH_RETRY_SECONDS = 300.0


def refresh_catalog(*, timeout: float = 15.0) -> int:
    """Fetch every model entry from the account's Codex catalog into the disk cache.

    Returns the number of entries cached. Called lazily the first time persistent mode is asked
    for, never on the normal request path.
    """
    global _LAST_FETCH_ATTEMPT
    now = time.time()
    if now - _LAST_FETCH_ATTEMPT < _FETCH_RETRY_SECONDS:
        return 0
    _LAST_FETCH_ATTEMPT = now
    try:
        import httpx

        from agent.codex_headers import codex_account_headers
        from agent.model_metadata import _codex_catalog_urls
        from hermes_cli.auth_codex import resolve_codex_catalog_credentials

        token, base = resolve_codex_catalog_credentials()
        if not token:
            return 0
        headers = {"Authorization": f"Bearer {token}", **codex_account_headers(token)}
        # Honour the ambient proxy (the gateway unit carries HTTP(S)_PROXY/ALL_PROXY); an explicit
        # HERMES_CODEX_CATALOG_PROXY still wins. trust_env=False here made every fetch bypass the
        # proxy and time out on a host where chatgpt.com is only reachable through it.
        proxy = os.environ.get("HERMES_CODEX_CATALOG_PROXY") or None
        trust_env = proxy is None
        for url in _codex_catalog_urls(base):
            try:
                kwargs = {"proxy": proxy} if proxy else {}
                resp = httpx.get(url, headers=headers, timeout=timeout, trust_env=trust_env, **kwargs)
            except Exception:
                continue
            if resp.status_code != 200:
                continue
            entries = {str(e.get("slug")): e for e in (resp.json().get("models") or []) if e.get("slug")}
            if entries:
                _save_cache(entries)
                return len(entries)
    except Exception:
        logger.debug("persistent: catalog refresh failed", exc_info=True)
    return 0


def catalog_entry(model: Optional[str], *, fetch: bool = False) -> Optional[dict]:
    """The model's catalog entry from the disk cache.

    ``fetch`` is for the REQUEST path only: ``supports_persistent`` runs once per model while the
    picker builds its list, so a cache miss there must return None immediately — a lazy network
    fetch per model stalled the picker for minutes (declared 2026-12-18).
    """
    bare = bare_model(model).strip().lower().rsplit("/", 1)[-1]
    if not bare:
        return None
    data = _load_cache()
    entry = data.get(bare)
    if entry is None and fetch:
        if refresh_catalog():
            entry = _load_cache().get(bare)
    return entry


def is_persistent_alias(model: Optional[str]) -> bool:
    """Whether this id is the ``-persistent`` picker alias."""
    return (model or "").strip().lower().endswith(PERSISTENT_MODEL_SUFFIX)


def bare_model(model: Optional[str]) -> str:
    """The base slug for a picker alias (``-900k`` then ``-persistent`` removed, vendor prefix kept)."""
    raw = (model or "").strip()
    if raw.lower().endswith("-900k"):          # the context variant wraps the mode alias
        raw = raw[: -len("-900k")]
    if raw.lower().endswith(PERSISTENT_MODEL_SUFFIX):
        raw = raw[: -len(PERSISTENT_MODEL_SUFFIX)]
    return raw


def supports_persistent(model: Optional[str]) -> bool:
    """Whether the catalog advertises the persistent level for this model (memoized)."""
    key = bare_model(model).lower().rsplit("/", 1)[-1]
    if key in _SUPPORT_CACHE:
        return _SUPPORT_CACHE[key]
    entry = catalog_entry(model)
    supported = bool(entry) and PERSISTENT_LEVEL in [
        str(level.get("effort", "")).strip().lower()
        for level in (entry.get("supported_reasoning_levels") or [])
        if isinstance(level, dict)
    ]
    _SUPPORT_CACHE[key] = supported
    return supported


def _budget(entry: dict) -> dict:
    return ((entry.get("model_messages") or {}).get("persistent_turn_budget") or {})


def deadline_for(scope: str, entry: dict, *, now: Optional[float] = None, turn_index: Optional[int] = None) -> str:
    """The ISO deadline for this scope.

    codex-rs renews on two triggers (``persistent_deadline_refreshes_only_on_new_turns`` /
    ``..._during_an_unattended_turn``): a NEW user turn starts a fresh window, and a request at
    least ``refresh_interval_seconds`` after the start or the last renewal renews it in place.
    ``turn_index`` (how many user messages the payload carries) is what identifies a new turn;
    without it only the interval applies.
    """
    now = time.time() if now is None else now
    budget = _budget(entry)
    budget_seconds = int(budget.get("budget_seconds") or _DEFAULT_BUDGET_SECONDS)
    refresh = budget.get("refresh_interval_seconds")
    refresh = int(refresh) if isinstance(refresh, (int, float)) and refresh > 0 else 0

    previous = _DEADLINES.get(scope)
    index = turn_index if turn_index is not None else (previous[0] if previous else 0)
    if previous is None or previous[0] != index:
        started, renewed = now, now          # a new turn: fresh 24h
    else:
        _, started, renewed = previous
        if refresh and now - renewed >= refresh:
            started = renewed = now          # unattended turn: renew in place
    _DEADLINES[scope] = (index, started, renewed)
    return datetime.fromtimestamp(started + budget_seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def reset_turn(scope: str) -> None:
    """Start a fresh turn for this scope (new user message ⇒ a new budget)."""
    _DEADLINES.pop(scope, None)


def render(entry: dict, deadline: str, *, async_tool: str = ASYNC_HINT) -> str:
    """The two developer blocks codex-rs appends, rendered for this wire."""
    messages = entry.get("model_messages") or {}
    mode = str(messages.get("persistent_instructions") or "").strip()
    if mode:
        mode = (
            mode.replace("{{ approval_request_channel }}", "")
            .replace("{{ async_message_tool }}", async_tool)
            .replace("clock.curr_time", CLOCK_HINT)
        )
    budget = _budget(entry)
    body = (
        str(budget.get("instructions") or "").strip()
        .replace("clock.curr_time", CLOCK_HINT)
        .replace("{{ wait_channel }}", WAIT_HINT)
    )
    template = str(budget.get("deadline_template") or _DEFAULT_DEADLINE_TEMPLATE)
    deadline_line = template.replace("{{ deadline }}", deadline)

    blocks: list[str] = []
    if mode:
        blocks.append(f"<persistent_mode>\n{mode}\n</persistent_mode>")
    if body:
        blocks.append(f"<developer_instructions>{body}</developer_instructions>\n\n{deadline_line}")
    elif deadline_line:
        blocks.append(deadline_line)
    # Harness adaptation (our wording, not the vendor's): codex-rs has dedicated sleep/async-message
    # tools; here the shell is the wait channel and assistant text already streams.
    blocks.append(f"To wait between checks, use {WAIT_HINT}. Interim updates need no tool: {ASYNC_HINT}.")
    return "\n\n".join(blocks)


def instructions_for(
    model: Optional[str],
    scope: str,
    *,
    requested_effort: Optional[str],
    async_tool: str = ASYNC_HINT,
    turn_index: Optional[int] = None,
) -> Optional[str]:
    """The persistent block to append to ``instructions``, or ``None`` when the mode is off.

    ``None`` means "not a persistent request": the caller keeps whatever effort/clamping it had.
    """
    if str(requested_effort or "").strip().lower() != PERSISTENT_LEVEL:
        return None
    entry = catalog_entry(model, fetch=True)
    if not entry or not supports_persistent(model):
        logger.warning("persistent: %s does not advertise the level; sending the request unchanged", model)
        return None
    return render(entry, deadline_for(scope, entry, turn_index=turn_index), async_tool=async_tool)
