"""Pay-in-person (2026-12-06): the decline text is fixed wording, the client sees it before
tapping Decline, and "Text them myself" sends nothing and keeps the AI paused."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pay_in_person  # noqa: E402

_GSM7_BAD = "—–‘’“”…"


def test_decline_message_wording():
    t = pay_in_person.decline_message("Sarah Miller")
    assert t.startswith("Thanks for waiting, Sarah. Unfortunately, to book this appointment it does need to be prepaid.")
    assert t.endswith("Still want me to send over the link so you can grab your spot?")
    assert pay_in_person.decline_message(None).startswith("Thanks for waiting. Unfortunately")
    assert not any(c in t for c in _GSM7_BAD) and t.isascii()


class _Conn:
    def __init__(self, claimed):
        self.claimed, self.sql = claimed, []

    async def fetchrow(self, q, *a):
        self.sql.append(q)
        return self.claimed

    async def execute(self, q, *a):
        self.sql.append(q)


class _Acq:
    def __init__(self, c):
        self.c = c

    async def __aenter__(self):
        return self.c

    async def __aexit__(self, *a):
        return False


class _Pool:
    def __init__(self, c):
        self.c = c

    def acquire(self):
        return _Acq(self.c)


def _run(claimed, monkeypatch):
    conn = _Conn(claimed)

    async def fake_pool():
        return _Pool(conn)

    async def boom(*a, **k):
        raise AssertionError("Text them myself must not text the patient")

    import booking_engine as be
    monkeypatch.setattr(pay_in_person, "get_pool", fake_pool)
    monkeypatch.setattr(be, "_text_patient", boom)
    return conn, asyncio.run(pay_in_person.manual(7, 1))


def test_manual_keeps_ai_paused_and_sends_nothing(monkeypatch):
    conn, res = _run({"phone": "+17542485326", "name": "Sarah"}, monkeypatch)
    assert res == {"ok": True, "phone": "+17542485326", "name": "Sarah"}
    assert any("status = 'escalated'" in q for q in conn.sql)  # thread stays paused
    assert not any("ai_active" in q for q in conn.sql)


def test_manual_on_answered_request_raises(monkeypatch):
    import booking_engine as be
    import pytest
    with pytest.raises(be.BookingError):
        _run(None, monkeypatch)
