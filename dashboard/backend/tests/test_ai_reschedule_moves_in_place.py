"""A reschedule by the AI agent must move the confirmed (paid) booking behind the
lead's appointment in place, and never hold a second slot or text a second pay
link (Katie, Pinnacle, 2026-12-06). With nothing movable it raises
NO_MOVABLE_BOOKING instead of falling through to the paid flow.
Run: python -m pytest dashboard/backend/tests/test_ai_reschedule_moves_in_place.py"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import booking_conversion as bc  # noqa: E402
import booking_engine as be  # noqa: E402


def _setup(monkeypatch, row):
    calls = {"moved": [], "reserved": 0, "sql": [], "args": []}

    class Conn:
        async def fetchrow(self, sql, *a):
            calls["sql"].append(sql)
            calls["args"].append(a)
            return row

    class Acquire:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *a):
            return False

    class Pool:
        def acquire(self):
            return Acquire()

    async def fake_event(client_id):
        return {"booking_slug": "x"}, {"id": 1, "price_cents": 4900, "slug": "assessment"}

    async def fake_pool():
        return Pool()

    async def fake_tz(conn, client_id, s):
        return "America/Chicago"

    async def fake_move(booking_id, start_iso, agent=False):
        calls["moved"].append((booking_id, start_iso))

    async def fake_reserve(*a, **k):
        calls["reserved"] += 1
        return {"token": "t"}

    monkeypatch.setattr(bc, "_ai_event", fake_event)
    monkeypatch.setattr(bc, "get_pool", fake_pool)
    monkeypatch.setattr(be, "client_timezone", fake_tz)
    monkeypatch.setattr(be, "reschedule_booking", fake_move)
    monkeypatch.setattr(be, "reserve", fake_reserve)
    return calls


def _book(**kw):
    return asyncio.run(bc.ai_book(5, "+15014828899", "Katie", "2026-12-07", "11:00", reschedule=True, **kw))


def _row(moves=0, hours=20):
    return {"id": 16, "reschedule_count": moves, "start_at": datetime.now(timezone.utc) + timedelta(hours=hours)}


def test_moves_the_bookings_own_appointment_in_place(monkeypatch):
    calls = _setup(monkeypatch, _row())
    res = _book(appointment_id=119)
    assert res.get("moved") and not res.get("link")
    assert calls["moved"] == [(16, "2026-12-07T17:00:00Z")]  # 11am CST
    assert calls["reserved"] == 0
    assert calls["args"][0] == (5, 119)  # scoped to the client and that appointment


def _raises_no_movable(monkeypatch, row, **kw):
    calls = _setup(monkeypatch, row)
    try:
        _book(**kw)
    except be.BookingError as e:
        assert str(e) == bc.NO_MOVABLE_BOOKING
    else:
        raise AssertionError("expected NO_MOVABLE_BOOKING")
    assert calls["moved"] == [] and calls["reserved"] == 0  # never the paid flow


def test_no_linked_booking_never_falls_through(monkeypatch):
    _raises_no_movable(monkeypatch, None, appointment_id=119)  # Calendly/GHL/manual appointment
    _raises_no_movable(monkeypatch, _row(), appointment_id=None)


def test_move_cap_and_last_minute_go_to_a_human(monkeypatch):
    _raises_no_movable(monkeypatch, _row(moves=bc.MAX_AGENT_MOVES), appointment_id=119)
    _raises_no_movable(monkeypatch, _row(hours=1), appointment_id=119)
