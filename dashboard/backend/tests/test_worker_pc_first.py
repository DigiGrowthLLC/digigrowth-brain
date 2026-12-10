"""PC-first worker (2026-12-10): the SMS setter worker can run on the PC and on
the laptop. The laptop stands by while pc_online is true, so the laptop's own
check-ins must never count as the PC's, and a send-info entry that's already
done must never text/email the prospect a second time."""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import send_info_queue  # noqa: E402
import sms_setter_ai  # noqa: E402


class FakeConn:
    def __init__(self, settings=None):
        self.settings = dict(settings or {})

    async def fetchrow(self, sql, key):
        return {"value": self.settings[key]} if key in self.settings else None

    async def execute(self, sql, key, value):
        self.settings[key] = value


def _ago(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


PC, LAPTOP = sms_setter_ai.HEARTBEAT_KEY, sms_setter_ai.HEARTBEAT_KEY + ":laptop"


def test_laptop_checkin_does_not_count_as_pc():
    conn = FakeConn()
    asyncio.run(sms_setter_ai.record_heartbeat(conn, "laptop"))
    assert PC not in conn.settings
    status = asyncio.run(sms_setter_ai.worker_status(conn))
    assert status["pc_online"] is False
    assert status["worker_online"] is True
    assert status["worker_machine"] == "laptop"


def test_unlabelled_checkin_is_the_pc():
    """The PC's worker sends no machine label; it must still be the PC."""
    for machine in (None, "pc", "something-else"):
        conn = FakeConn()
        asyncio.run(sms_setter_ai.record_heartbeat(conn, machine))
        assert list(conn.settings) == [PC]
        assert asyncio.run(sms_setter_ai.worker_status(conn))["pc_online"] is True


def test_pc_wins_when_both_online():
    conn = FakeConn({PC: _ago(30), LAPTOP: _ago(10)})
    status = asyncio.run(sms_setter_ai.worker_status(conn))
    assert status["pc_online"] is True
    assert status["worker_machine"] == "pc"


def test_pc_stays_online_through_a_long_pass():
    """The PC counts as online for PC_ONLINE_SECONDS, longer than the Inbox's
    3-minute window, so a slow pass on an older PC worker isn't a handover."""
    conn = FakeConn({PC: _ago(sms_setter_ai.WORKER_ONLINE_SECONDS + 60)})
    status = asyncio.run(sms_setter_ai.worker_status(conn))
    assert status["pc_online"] is True


def test_silent_pc_is_offline():
    conn = FakeConn({PC: _ago(sms_setter_ai.PC_ONLINE_SECONDS + 5)})
    status = asyncio.run(sms_setter_ai.worker_status(conn))
    assert status["pc_online"] is False
    assert status["worker_online"] is False
    assert status["pc_last_seen"] == conn.settings[PC]


def test_bad_or_naive_timestamps_do_not_crash():
    naive = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    conn = FakeConn({PC: naive, LAPTOP: "not a date"})
    status = asyncio.run(sms_setter_ai.worker_status(conn))
    assert status["pc_online"] is True


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Ctx:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _Ctx()


def _send_info_conn(status, sent):
    class Conn:
        def __init__(self):
            self.status = status

        async def fetchrow(self, sql, *args):
            return {"id": 7, "status": self.status, "kind": "send_info", "c_id": "c1", "phone": "+15555550100",
                    "email": "", "owner": "Pat", "business": "PT Co", "notes": ""}

        async def fetchval(self, sql, queue_id, expected):
            # The compare-and-swap claim: only one caller wins.
            if self.status == expected and self.status not in ("done", "sending"):
                self.status = "sending"
                return queue_id
            return None

        async def execute(self, sql, *args):
            if "status = 'done'" in sql:
                self.status = "done"
    return Conn()


def _patch(monkeypatch, conn, sent):
    async def get_pool():
        return _Pool(conn)

    import routers.sms as sms_router

    async def fake_send(*a, **k):
        sent.append("sms")
    monkeypatch.setattr(send_info_queue, "get_pool", get_pool)
    monkeypatch.setattr(sms_router, "send_info_message", fake_send)


def test_done_send_info_entry_is_not_sent_again(monkeypatch):
    sent = []
    _patch(monkeypatch, _send_info_conn("done", sent), sent)
    out = asyncio.run(send_info_queue.complete(7, "https://example.com/v"))
    assert out["already_done"] is True
    assert sent == []


def test_send_info_entry_sends_once_when_completed_twice(monkeypatch):
    sent = []
    _patch(monkeypatch, _send_info_conn("pending", sent), sent)
    asyncio.run(send_info_queue.complete(7, "https://example.com/v"))
    second = asyncio.run(send_info_queue.complete(7, "https://example.com/v2"))
    assert sent == ["sms"]
    assert second["already_done"] is True
