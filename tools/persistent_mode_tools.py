"""In-turn clock and waiting — the two capabilities Codex's persistent mode hands the model.

`codex-rs` gives persistent turns a `clock.curr_time` tool and a sleep tool, so the model can check
how much of its 24-hour budget is left and can wait for an external condition instead of ending the
turn. Hermes' `terminal` tool can do both (`date -u`, `sleep N`), but each costs a shell round trip
and the model has to remember the quoting; these are the same two capabilities as first-class tools.

Scope: both are ordinary, side-effect-free reads (sleep returns the time it actually waited), so they
live in the `terminal` toolset beside the shell they replace. A wait is capped at
:data:`MAX_WAIT_SECONDS` per call — the tool's own ``execution_timeout`` is raised above that cap, so
a legitimate 10-minute wait is not killed by the generic tool deadline.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from tools.registry import registry, tool_error

#: Longest single wait. Longer monitoring is a repeat call (or a cron job), never one blocking call.
MAX_WAIT_SECONDS = 600


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


CLOCK_SCHEMA = {
    "name": "clock_curr_time",
    "description": (
        "Current UTC time. Call it to check elapsed time or how much of a long task's budget is left "
        "(persistent mode runs against a deadline, and time spent waiting on tools counts)."
    ),
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}

SLEEP_SCHEMA = {
    "name": "sleep_seconds",
    "description": (
        "Wait inside the current turn before checking again — for polling a deployment, a queue, a "
        "slow file, or any external condition. Prefer this over ending the turn and asking the user "
        "to come back. One call waits at most 600 seconds; call it again to wait longer. Do not use "
        "it when there is other useful work to do first."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_WAIT_SECONDS,
                "description": f"Whole seconds to wait (1..{MAX_WAIT_SECONDS}).",
            },
            "reason": {
                "type": "string",
                "description": "Optional short note on what is being waited for (shown in the result).",
            },
        },
        "required": ["seconds"],
        "additionalProperties": False,
    },
}


def clock_curr_time() -> str:
    """Current UTC time plus its epoch, for the model's own arithmetic."""
    now = datetime.now(timezone.utc)

    return f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} (epoch {int(now.timestamp())})"


def sleep_seconds(seconds: object = 0, reason: object = "") -> str:
    """Block for ``seconds`` (1..MAX_WAIT_SECONDS) and report the real elapsed time."""
    try:
        secs = int(str(seconds).strip())
    except (TypeError, ValueError):
        return tool_error(f"seconds must be an integer between 1 and {MAX_WAIT_SECONDS}")

    if secs < 1 or secs > MAX_WAIT_SECONDS:
        return tool_error(
            f"seconds must be between 1 and {MAX_WAIT_SECONDS}; call again to wait longer"
        )

    note = str(reason or "").strip()
    started = time.monotonic()
    time.sleep(secs)
    waited = time.monotonic() - started

    tail = f" waiting for {note}" if note else ""
    return f"waited {waited:.1f}s{tail}; now {_iso_now()}"


registry.register(
    name="clock_curr_time",
    toolset="terminal",
    schema=CLOCK_SCHEMA,
    handler=lambda args, **kw: clock_curr_time(),
    emoji="🕒",
    description="Current UTC time (persistent-mode budget checks)",
)

registry.register(
    name="sleep_seconds",
    toolset="terminal",
    schema=SLEEP_SCHEMA,
    handler=lambda args, **kw: sleep_seconds(args.get("seconds"), args.get("reason")),
    emoji="⏳",
    description="Wait inside the turn (max 600s per call)",
    execution_timeout=MAX_WAIT_SECONDS + 30,
)
