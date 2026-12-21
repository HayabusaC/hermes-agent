"""Local-day bucketing of the usage panel's ``daily`` read (``/api/analytics/usage``).

The fork windows and day-buckets the per-call usage rows on their own ``last_seen`` (see
persistence/conversation/usage.py) instead of the sessions row's ``started_at``, so each case
seeds a usage row written at the intended local instant.
"""
import os
import time

import pytest

from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_holder import raw_holder
from tests.fixtures.storage_seed import seed_session

_USAGE_INSERT = (
    "INSERT INTO session_model_usage (session_id, model, billing_provider, billing_base_url,"
    " billing_mode, task, api_call_count, input_tokens, output_tokens, cache_read_tokens,"
    " cache_write_tokens, reasoning_tokens, estimated_cost_usd, actual_cost_usd, cost_status,"
    " cost_source, first_seen, last_seen)"
    " VALUES (?, 'm', 'p', '', '', '', 1, 10, 1, 0, 0, 0, 0, 0, NULL, NULL, ?, ?)"
)


class TestUsageDailyBuckets:
    """``daily`` buckets usage rows by the local calendar day of their ``last_seen``."""

    @pytest.fixture(autouse=True)
    def _setup(self, monkeypatch, _isolate_hermes_home):
        try:
            from starlette.testclient import TestClient
        except ImportError:
            pytest.skip("fastapi/starlette not installed")

        from hermes_cli.web_server import app, _SESSION_HEADER_NAME, _SESSION_TOKEN

        self.client = TestClient(app)
        self.client.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN

    def _daily_for_local_starts(self, tz_name, local_starts):
        """Seed one session per naive local start in ``tz_name``; return the daily buckets."""
        from zoneinfo import ZoneInfo

        db = open_persistence(profile_scope())
        try:
            for i, local in enumerate(local_starts):
                sid = seed_session(db, f"day-bucket-{i}", "cli")
                written_at = local.replace(tzinfo=ZoneInfo(tz_name)).timestamp()
                raw_holder(db)._execute_write(lambda conn, sid=sid, ts=written_at: (
                    conn.execute("UPDATE sessions SET started_at = ? WHERE id = ?", (ts, sid)),
                    conn.execute(_USAGE_INSERT, (sid, ts, ts))))
        finally:
            db.close()
        original_tz = os.environ.get("TZ")
        try:
            os.environ["TZ"] = tz_name
            time.tzset()
            resp = self.client.get("/api/analytics/usage?days=365")
        finally:
            if original_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = original_tz
            time.tzset()
        assert resp.status_code == 200
        return {row["day"]: row["sessions"] for row in resp.json()["daily"]}

    @pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs a POSIX process timezone switch")
    def test_analytics_daily_buckets_use_local_day(self):
        """A call at 02:00 IST is counted on that local day, as /insights counts it (not the UTC day before)."""
        from datetime import datetime, timedelta

        yesterday = (datetime.now() - timedelta(days=1)).replace(hour=2, minute=0, second=0, microsecond=0)
        daily = self._daily_for_local_starts("Asia/Kolkata", [yesterday])
        assert daily == {yesterday.strftime("%Y-%m-%d"): 1}

    @pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs a POSIX process timezone switch")
    def test_analytics_daily_buckets_follow_dst_offset_per_session(self):
        """23:30 local stays on its own day in both EST and EDT; one fixed offset for the range misplaces one."""
        from datetime import datetime, timedelta

        # The latest past day in January (EST) and in July (EDT), both inside the 365-day window.
        recent = [(datetime.now() - timedelta(days=n)).replace(hour=23, minute=30, second=0, microsecond=0) for n in range(2, 360)]
        starts = [next(d for d in recent if d.month == m) for m in (1, 7)]
        daily = self._daily_for_local_starts("America/New_York", starts)
        assert daily == {s.strftime("%Y-%m-%d"): 1 for s in starts}
