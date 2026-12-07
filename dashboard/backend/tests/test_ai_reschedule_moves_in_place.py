"""A reschedule by the AI agent must move the confirmed (paid) booking in place,
never hold a second slot or text a second pay link (Katie, Pinnacle, 2026-12-06).
Run: python -m pytest dashboard/backend/tests/test_ai_reschedule_moves_in_place.py"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import booking_conversion as bc  # noqa: E402
import booking_engine as be  # noqa: E402


class _Conn:
    async def fetchval(self, *a, **k):
        return 16  # the lead's confirmed booking id


class _Acquire:
    async def __aenter__(self):
        return _Conn()

    async def __aexit__(self, *a):
        return False


class _Pool:
    def acquire(self):
        return _Acquire()


def test_reschedule_moves_booking_and_never_reserves(monkeypatch):
    calls = {"moved": [], "reserved": 0}

    async def fake_event(client_id):
        return {"booking_slug": "x"}, {"id": 1, "price_cents": 4900, "slug": "assessment"}

    async def fake_pool():
        return _Pool()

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

    res = asyncio.run(bc.ai_book(5, "+15014828899", "Katie", "2026-12-07", "11:00", reschedule=True))

    assert res.get("moved") and not res.get("link")
    assert calls["moved"] == [(16, "2026-12-07T17:00:00Z")]  # 11am CST
    assert calls["reserved"] == 0
