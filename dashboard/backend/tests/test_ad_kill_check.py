"""Kill rules for the daily ad check (Dylan, 2026-12-09). The check never pauses by itself."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ad_kill_check as k

CFG = {"cpl": 30.0}


def ad(**kw):
    base = dict(spend=0, impressions=0, link_clicks=0, leads=0, booked=0, days_live=10, video_views_3s=None)
    base.update(kw)
    return base


def v(**kw):
    return k.judge(ad(**kw), CFG)["verdict"]


def test_too_early_by_days_even_if_terrible():
    assert v(spend=100, days_live=3) == "too_early"


def test_too_early_by_spend():
    assert v(spend=40, impressions=800, leads=1) == "too_early"


def test_kill_zero_leads_at_2x():
    assert v(spend=60, impressions=2000) == "kill"


def test_kill_cpl_over_2x():
    assert v(spend=130, impressions=2000, leads=2) == "kill"


def test_kill_weak_ctr_and_hook():
    assert v(spend=20, impressions=4000, link_clicks=10) == "kill"
    assert v(spend=20, impressions=4000, link_clicks=60, video_views_3s=400, leads=1) == "kill"


def test_hook_rule_skips_statics():
    assert v(spend=20, impressions=4000, link_clicks=60, leads=1) != "kill"


def test_kill_mature_leads_without_bookings():
    assert v(spend=200, impressions=9000, link_clicks=90, leads=10, mature_leads=10, booked=0) == "kill"


def test_recent_leads_without_bookings_are_not_killed():
    # 10 leads, but all under 7 days old: they may still book.
    assert v(spend=100, impressions=9000, link_clicks=90, leads=10, mature_leads=2, booked=0) != "kill"


def test_booking_rate_counts_only_mature_leads():
    assert k.booking_rate(dict(mature_leads=8, mature_booked=2)) == 25
    assert k.booking_rate(dict(mature_leads=2, mature_booked=1)) is None


def test_protected_when_booking_cost_under_target():
    assert v(spend=200, impressions=9000, link_clicks=20, leads=2, booked=3) == "protected"


def test_watch_between_target_and_2x():
    assert v(spend=70, impressions=3000, link_clicks=30, leads=2) == "watch"


def test_keep_when_under_target():
    assert v(spend=70, impressions=3000, link_clicks=30, leads=4) == "keep"


def test_stop_date_is_set():
    assert str(k.STOP_DATE) == "2027-01-08"


def test_every_checked_client_has_a_target_cpl():
    for cid, cfg in k.CLIENTS.items():
        assert cfg.get("cpl", 0) > 0, cid


def test_zero_leads_with_traffic_is_watch_not_keep():
    assert v(spend=20, impressions=3500, link_clicks=40, leads=0) == "watch"


def test_video_with_no_3s_views_is_killed_on_hook():
    assert v(spend=20, impressions=5000, link_clicks=60, leads=1, video_views_3s=0) == "kill"


def test_token_never_in_query_string():
    import inspect
    src = inspect.getsource(k)
    assert '"access_token"' not in src


def test_ceiling_spares_an_ad_slightly_over_target():
    # $17 CPL on $3x spend vs $15 target: close enough to keep watching, not kill.
    c = {"cpl": 15.0}
    assert k.judge(ad(spend=119, impressions=2600, link_clicks=40, leads=7), c)["verdict"] == "watch"
    assert k.judge(ad(spend=119, impressions=2600, link_clicks=40, leads=3), c)["verdict"] == "kill"


def test_booking_target_is_the_guarantee_breakeven():
    for cid, cfg in k.CLIENTS.items():
        assert k.cpb_target(cfg) == 90.0, cid
