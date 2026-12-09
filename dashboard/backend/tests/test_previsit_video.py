"""Pre-visit video (previsit_video.py): GSM-7 text, template fill, holdout."""
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_sms_templates_gsm7 import _GSM7


def test_video_lines_are_gsm7():
    import previsit_video as pv
    for line in (pv.CONFIRM_LINE, pv.REMINDER_LINE):
        bad = [ch for ch in line.format(url="https://booking.digigrowthllc.com/booking/abc/video") if ch not in _GSM7]
        assert not bad, f"non-GSM-7 characters: {bad}"


def test_fill_expands_and_blanks_video_line(monkeypatch):
    import client_appointment_reminders as car
    # %-d (no zero pad) is Linux-only; production runs on Linux, tests may run on Windows.
    monkeypatch.setattr(car, "_format_date_time", lambda *_: ("Sunday, December 20", "8:00 AM MST"))
    row = {"appointment_at": datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc),
           "prospect_timezone": "America/Denver", "prospect_name": "Sam Lee"}
    tpl = "Hi {first_name}, you're booked with {business} on {date} at {time}. {video_line} {contact}"
    with_video = car._fill(tpl, row, "Boulder Body Solutions", "Call us.", "Watch: https://x/y")
    assert "Watch: https://x/y" in with_video
    without = car._fill(tpl, row, "Boulder Body Solutions", "Call us.", "")
    assert "{video_line}" not in without and "  " not in without


def test_holdout_is_one_in_five_and_stable():
    import previsit_video as pv
    held = [i for i in range(1, 101) if pv.is_holdout(i)]
    assert len(held) == 20
    assert pv.is_holdout(10) == pv.is_holdout(10)
