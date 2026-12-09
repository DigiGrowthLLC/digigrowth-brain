"""A skipped automated text must say so (return False): the voice agent told a
caller "I just texted you" when send_client_sms silently skipped (Pinnacle test
calls, 2026-11-30)."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client_sms  # noqa: E402
import lead_flags  # noqa: E402


def test_unqualified_lead_returns_false(monkeypatch):
    async def yes(*a, **k):
        return True
    monkeypatch.setattr(lead_flags, "is_unqualified", yes)
    assert asyncio.run(client_sms.send_client_sms(5, "+17542485326", "hi", stage="ai_reply")) is False


def test_opted_out_lead_returns_false(monkeypatch):
    async def no(*a, **k):
        return False

    async def yes(*a, **k):
        return True
    monkeypatch.setattr(lead_flags, "is_unqualified", no)
    monkeypatch.setattr(lead_flags, "is_opted_out", yes)
    assert asyncio.run(client_sms.send_client_sms(5, "+17542485326", "hi", stage="ai_reply")) is False


def test_voice_pay_link_checks_the_send_result():
    src = (Path(__file__).resolve().parent.parent / "response_ai.py").read_text(encoding="utf-8")
    assert "if not await client_sms.send_client_sms(" in src
