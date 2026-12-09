"""Post-call follow-up: copy must stay GSM-7, never quote prices or call anything free,
and the cadence/send window must hold."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.test_sms_templates_gsm7 import _GSM7  # noqa: E402


def test_templates_gsm7_and_wording():
    import post_call_followup as p
    for key, text in p.TEMPLATE_DEFAULTS.items():
        bad = [c for c in text if c not in _GSM7]
        assert not bad, f"{key}: non-GSM-7 {bad}"
        low = text.lower()
        for banned in ("free", "$", "prepaid", "assessment"):
            assert banned not in low, f"{key} contains '{banned}'"
    for n, t in p.TEMPLATES.items():
        if "sms" in t:
            assert len(t["sms"]) <= 320, f"touch {n} SMS is more than 2 segments"


def test_cadence_and_channels():
    import post_call_followup as p
    days = [d.total_seconds() / 86400 for _, d, _ in p.TOUCHES]
    assert days == [0, 3, 6, 10, 14]
    assert p.TOUCHES[0][2] == ("sms", "email")
    for n, _, channels in p.TOUCHES:
        for ch in channels:
            assert (f"post_call_touch{n}_sms" if ch == "sms" else f"post_call_touch{n}_body") in p.TEMPLATE_DEFAULTS


def test_send_window_uses_prospect_timezone():
    import post_call_followup as p
    t = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)   # 10am ET, 7am PT
    assert p._in_window(t, "America/New_York")
    assert not p._in_window(t, "America/Los_Angeles")
    assert not p._in_window(t + timedelta(hours=11), "America/New_York")   # 9pm ET


def test_only_think_and_partner_start_followup():
    import post_call_followup as p
    assert set(p.FOLLOWUP_REASONS) == {"think", "partner"}
    assert set(p.FOLLOWUP_REASONS) <= set(p.REASONS)
