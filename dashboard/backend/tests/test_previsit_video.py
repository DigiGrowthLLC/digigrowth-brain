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


def test_video_url_uses_client_host_only_when_live(monkeypatch):
    import booking_engine as be
    import previsit_video as pv
    monkeypatch.setattr(be, "_LIVE_DOMAINS", {"pinnacle-physical-therapy": "book.pinnacledpt.com"})
    assert pv.video_url("tok", "pinnacle-physical-therapy") == "https://book.pinnacledpt.com/booking/tok/video"
    assert pv.video_url("tok", "boulder-body-solutions") == f"{be.BOOKING_BASE}/booking/tok/video"
    assert pv.video_url("tok") == f"{be.BOOKING_BASE}/booking/tok/video"


def test_video_page_manage_link_stays_on_our_host():
    import booking_engine as be
    import previsit_video as pv
    html = pv.render_page({"client_id": 5, "title": "t", "clinic": "c"}, "tok")
    assert f'href="{be.BOOKING_BASE}/booking/tok"' in html


def test_funnel_host_links_for_opted_in_client(monkeypatch):
    import booking_engine as be
    import previsit_video as pv
    monkeypatch.setattr(be, "_LIVE_DOMAINS", {})
    monkeypatch.setattr(be, "_FUNNEL_BOOKING", {"pinnacle-physical-therapy": "https://go.pinnacledpt.com/lp/pinnacle-physical-therapy-5"})
    assert be.booking_page_url("pinnacle-physical-therapy") == "https://go.pinnacledpt.com/lp/pinnacle-physical-therapy-5/book"
    assert pv.video_url("tok", "pinnacle-physical-therapy") == "https://go.pinnacledpt.com/lp/pinnacle-physical-therapy-5/booking/tok/video"
    assert be.booking_page_url("someone-else") == f"{be.BOOKING_BASE}/someone-else"
    # a live booking host of their own still wins
    monkeypatch.setattr(be, "_LIVE_DOMAINS", {"pinnacle-physical-therapy": "book.pinnacledpt.com"})
    assert be.booking_page_url("pinnacle-physical-therapy") == "https://book.pinnacledpt.com"


def test_video_page_file_url_follows_the_host_path():
    import previsit_video as pv
    ctx = {"client_id": 5, "title": "t", "clinic": "c"}
    assert 'src="/booking/tok/video/file"' in pv.render_page(ctx, "tok")
    assert 'src="/lp/k-5/booking/tok/video/file"' in pv.render_page(ctx, "tok", "/lp/k-5/booking/tok/video/file")
