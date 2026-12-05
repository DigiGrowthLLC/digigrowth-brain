import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import email_handoff_sequence as h


class _Conn:
    def __init__(self, n, bounced):
        self.row = {"n": n, "bounced": bounced}

    async def fetchrow(self, *a, **k):
        return self.row


def _identity():
    return {"id": 1, "activated_at": datetime.now(timezone.utc) - timedelta(days=60)}


def _cap(n, bounced):
    return asyncio.run(h.effective_cap(_Conn(n, bounced), _identity()))


def test_clean_day_keeps_cap():
    assert _cap(20, 0) == h.DAILY_CAP_PER_IDENTITY


def test_two_bounces_at_ten_percent_halve_cap():
    assert _cap(20, 2) == h.DAILY_CAP_PER_IDENTITY // 2


def test_single_bounce_never_throttles():
    assert _cap(20, 1) == h.DAILY_CAP_PER_IDENTITY
    assert _cap(10, 1) == h.DAILY_CAP_PER_IDENTITY


def test_below_percent_threshold_keeps_cap():
    assert _cap(100, 3) == h.DAILY_CAP_PER_IDENTITY


def test_tiny_day_cannot_trip():
    assert _cap(h.THROTTLE_MIN_SENDS - 1, 3) == h.DAILY_CAP_PER_IDENTITY
