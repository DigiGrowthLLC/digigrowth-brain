"""Ad cost KPIs must only count bookings by ad-acquired leads (Dylan, 2026-12-09):
Pinnacle's 3 bookings were all database reactivation, yet cost per booking and
lead-to-booking showed real-looking numbers."""
import re

SRC = open("client_funnel.py", encoding="utf-8").read()


def test_cost_kpis_use_ad_lead_bookings_only():
    assert '"cost_per_booking": cost(ad_appts["booked"])' in SRC
    assert '"cost_per_show": cost(ad_appts["shows"])' in SRC
    assert '"cost_per_patient": cost(ad_appts["closed"])' in SRC
    assert '"lead_to_booking": _pct(ad_appts["booked"], all_leads)' in SRC


def test_no_cost_kpi_divides_by_total_bookings():
    assert not re.search(r'"cost_per_(booking|show|patient)": cost\((booked|shows|patients)\)', SRC)


def test_appointments_grouped_by_ad_lead():
    assert "{ad_lead} AS ad_lead" in SRC and "GROUP BY 1, 2" in SRC
