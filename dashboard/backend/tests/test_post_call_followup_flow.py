"""Drives send_due() against a fake DB: touch order, timing, blueprint gating, stop on outcome change."""
import asyncio
import pytest
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import post_call_followup as p  # noqa: E402


class FakeConn:
    def __init__(self, st):
        self.st = st

    async def fetch(self, q, *a):
        if "FROM post_call_followups f JOIN" in q:
            return [self.st["row"]]
        if "FROM dialer_settings" in q:
            return []
        return []

    async def fetchrow(self, q, *a):
        return self.st.get("job")

    async def fetchval(self, q, *a):
        if "RETURNING id" in q and "sent ?" in q:   # atomic claim
            if a[1] in self.st["row"]["fu_sent"]:
                return None
            self.st["row"]["fu_sent"][a[1]] = a[2]
            return 1
        return None

    async def execute(self, q, *a):
        if "(sent - $2::text)" in q:   # release a failed claim
            self.st["row"]["fu_sent"].pop(a[1], None)
            self.st["row"]["fu_sent"][a[2]] = a[3]
        if "stopped_at = now()" in q and "SET stopped_at" in q:
            self.st["stopped"] = True
        if "post_call_followups SET blueprint_url" in q:
            pass


class FakePool:
    def __init__(self, st):
        self.st = st

    def acquire(self):
        st = self.st

        class Ctx:
            async def __aenter__(self_):
                return FakeConn(st)

            async def __aexit__(self_, *e):
                return False
        return Ctx()


@pytest.fixture(autouse=True)
def _restore():
    saved = (p.get_pool, p._send, p._blueprint_url, p._todo_once, p._in_window)
    yield
    p.get_pool, p._send, p._blueprint_url, p._todo_once, p._in_window = saved


def _run(started_ago, sent=None, blueprint=True, outcome="not_closed", send_result=(1, 1)):
    now = datetime.now(timezone.utc)
    row = {"fid": 1, "fu_started_at": now - started_ago, "fu_sent": dict(sent or {}), "id": 9,
           "outcome_close": outcome, "not_closed_reason": "think", "contact_id": "c1",
           "prospect_name": "Dr. Jaci", "prospect_phone": "+17542485326", "prospect_email": "a@b.com",
           "prospect_timezone": "America/New_York"}
    st = {"row": row, "job": {"url": "https://x/lp/a-blueprint"} if blueprint else None, "stopped": False}
    calls = []

    async def fake_pool():
        return FakePool(st)

    async def fake_send(r, touch, channels, url, tpl):
        calls.append((touch, channels, url))
        return send_result

    async def fake_bp(conn, cid):
        return "https://x/lp/a-blueprint" if blueprint else None

    async def fake_todo(conn, t, d):
        calls.append(("todo", t))

    p.get_pool, p._send, p._blueprint_url, p._todo_once = fake_pool, fake_send, fake_bp, fake_todo
    p._in_window = lambda *_: True
    asyncio.run(p.send_due())
    return calls, st


def test_touch1_sends_blueprint_both_channels():
    calls, _ = _run(timedelta(minutes=1))
    assert calls == [(1, ("sms", "email"), "https://x/lp/a-blueprint")]


def test_touch2_waits_until_day3_and_sends_one_at_a_time():
    calls, _ = _run(timedelta(days=2), sent={"1": "x"})
    assert calls == []
    calls, _ = _run(timedelta(days=3, minutes=1), sent={"1": "x"})
    assert [c[0] for c in calls] == [2]
    calls, _ = _run(timedelta(days=20), sent={"1": "x"})   # long overdue: still only the next touch
    assert [c[0] for c in calls] == [2]


def test_day6_adds_call_todo_and_last_touch_completes():
    calls, _ = _run(timedelta(days=6, minutes=1), sent={"1": "x", "2": "x"})
    assert any(c[0] == "todo" for c in calls) and calls[0][0] == 3
    calls, st = _run(timedelta(days=14, minutes=1), sent={"1": "x", "2": "x", "3": "x", "4": "x"})
    assert calls[0][0] == 5 and st["stopped"]


def test_touch1_waits_for_blueprint_then_gives_up_with_todo():
    calls, _ = _run(timedelta(hours=1), blueprint=False)
    assert calls == []
    calls, st = _run(timedelta(hours=13), blueprint=False)
    assert calls[0][0] == "todo" and not any(c[0] == 1 and c[1] for c in calls if c[0] != "todo")
    assert "1" in st["row"]["fu_sent"]


def test_outcome_change_stops_without_sending():
    calls, st = _run(timedelta(days=4), sent={"1": "x"}, outcome="closed")
    assert calls == [] and st["stopped"]


def test_failed_send_is_not_recorded_and_retries_then_todos():
    calls, st = _run(timedelta(minutes=1), send_result=(2, 0))
    assert "1" not in st["row"]["fu_sent"] and st["row"]["fu_sent"]["f1"] == 1   # retried next poll
    calls, st = _run(timedelta(minutes=1), sent={"f1": 2}, send_result=(2, 0))
    assert any(c[0] == "todo" for c in calls)


def test_touch_already_claimed_is_not_sent_again():
    calls, _ = _run(timedelta(minutes=1), sent={"1": "x"})
    assert calls == []   # touch 1 already claimed by the other run, day 3 not due
