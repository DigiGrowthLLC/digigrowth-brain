"""3-day appointment reminder (Dylan, 2026-12-27), for every client (step_order 20 = 72h before)
and for Dylan's own sales calls (reminder_engine '72h'). It is skipped for visits inside 60h,
never shifts a clinic's existing 24h/6h/1h copy, and a clinic with its own 3-day window keeps it.
Run (from dashboard/backend): python -m pytest tests/test_three_day_reminder.py"""
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client_appointment_reminders as car  # noqa: E402
import reminder_engine  # noqa: E402

NOW = datetime.now(timezone.utc)
STEPS = [{"step_order": o, "channel": "sms", "subject": None, "body": f"body{o}"} for o in (-2, 0, 2, 4, 20)]


class FakeConn:
    def __init__(self, store, windows):
        self.store, self.windows = store, windows

    async def fetch(self, sql, *a):
        if "FROM appointment_reminders ar" in sql:
            return [self.store["row"]]
        if "FROM client_sequence_steps" in sql:
            return STEPS
        raise AssertionError(sql[:80])

    async def fetchrow(self, sql, *a):
        return {"twilio_number": "+15550001111"}

    async def fetchval(self, sql, *a):
        return self.windows  # client_marketing_config.reminder_window_hours

    async def execute(self, sql, *a):
        if "reminder_steps_sent" in sql:
            self.store["sent"].update(json.loads(a[1]))


class FakePool:
    def __init__(self, store, windows):
        self.store, self.windows = store, windows

    @asynccontextmanager
    async def acquire(self):
        yield FakeConn(self.store, self.windows)


def run(hours_until, armed_hours_before, windows=None, sent=None):
    appt = NOW + timedelta(hours=hours_until)
    store = {"sent": dict(sent or {}), "texts": [],
             "row": {"id": 1, "lead_client_id": 5, "client_name": "Pinnacle", "contact_phone": "+15550002222",
                     "prospect_phone": "+15550002222", "prospect_name": "Eric Smith", "appointment_at": appt,
                     "reminders_armed_at": appt - timedelta(hours=armed_hours_before), "created_at": NOW - timedelta(days=9),
                     "reminder_steps_sent": json.dumps(sent or {})}}

    async def get_pool():
        return FakePool(store, windows)

    async def clinic_tz(*a, **k):
        return "America/Chicago"

    async def send_step(client_id, config, step, row, text):
        store["texts"].append(step["step_order"])
        return True

    car.get_pool, car.clinic_timezone, car._send_step = get_pool, clinic_tz, send_step
    car.lead_flags.in_quiet_hours = lambda tz, now: False
    asyncio.run(car.send_due_reminders())
    return store


def test_three_days_out_sends_only_the_3_day_text():
    st = run(hours_until=71.5, armed_hours_before=24 * 7)
    # 71.5h left is under 72h but over 60h: the advance reminder goes out
    assert st["texts"] == [20] and "20" in st["sent"]


def test_visit_inside_60h_never_gets_a_3_day_text_but_keeps_24h_logic():
    st = run(hours_until=55, armed_hours_before=24 * 7)
    assert st["texts"] == [] and st["sent"].get("20") == "skipped"
    st = run(hours_until=23, armed_hours_before=24 * 7, sent={"20": "skipped"})
    assert st["texts"] == [0]  # the clinic's own 24h text, untouched by the new step


def test_booked_inside_3_days_skips_it():
    st = run(hours_until=50, armed_hours_before=60)
    assert 20 not in st["texts"]


def test_clinic_with_its_own_72h_window_is_left_alone():
    st = run(hours_until=71, armed_hours_before=24 * 7, windows=[72, 24])
    assert 20 not in st["texts"] and st["texts"] == [0]  # its touch 0 is the 72h text already


def test_personal_engine_has_a_72h_window_first_with_its_own_copy():
    assert reminder_engine._WINDOWS[0] == ("72h", "reminder_72h_sent_at", 72, "72h")
    assert "72h" in reminder_engine.TEMPLATE_INSTANCES and "reminder_72h_sms" in reminder_engine.TEMPLATE_DEFAULTS
    assert "—" not in reminder_engine._72H_SMS_DEFAULT  # GSM-7: no em dash
