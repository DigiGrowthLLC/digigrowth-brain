"""Regression check: reactivation SMS templates must stay GSM-7 (no em dash, curly quotes, emoji).
Non-GSM-7 characters force UCS-2 and double Twilio segment cost."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# GSM-7 basic set + extension table
_GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
    "^{}\\[~]|€"
)


def test_reactivation_playbooks_are_gsm7():
    import client_reactivation as r
    bad = []
    for key, pb in r.PLAYBOOKS.items():
        for t in pb.get("touches", []):
            for ch in t["body"]:
                if ch not in _GSM7:
                    bad.append((key, t["day"], repr(ch)))
    assert not bad, f"non-GSM-7 characters in SMS templates: {bad}"


def test_client_directed_stages_are_thread_logged():
    """Rule (2026-12-06): every text to a client shows in their OS text thread."""
    import client_sms
    import client_thread_log
    assert "escalation_alert" in client_thread_log.CLIENT_DIRECTED_STAGES
    assert client_sms.CLIENT_DIRECTED_STAGES is client_thread_log.CLIENT_DIRECTED_STAGES
