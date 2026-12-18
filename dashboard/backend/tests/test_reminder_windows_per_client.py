"""Appointment reminder windows are per client (Boulder, 2026-12-18: 3 days + 24 hours
so Dr. Shaver can refill a slot when a patient moves). Everyone else keeps 24h / 6h / 1h.
Run: python -m pytest dashboard/backend/tests/test_reminder_windows_per_client.py"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client_appointment_reminders as car  # noqa: E402


class _Conn:
    def __init__(self, value):
        self.value = value

    async def fetchval(self, *a):
        return self.value


def _windows(value):
    return asyncio.run(car.window_hours(_Conn(value), 1))


def test_default_windows_unchanged():
    assert _windows(None) == [24, 6, 1]
    assert _windows([]) == [24, 6, 1]


def test_custom_windows_used():
    assert _windows([72, 24]) == [72, 24]


def test_bad_windows_fall_back_to_default():
    assert _windows([72, 0]) == [24, 6, 1]
    assert _windows([-5]) == [24, 6, 1]


def test_progress_uses_the_clients_windows():
    appt = datetime.now(timezone.utc) + timedelta(days=5)
    row = {"reminder_steps_sent": {}, "appointment_at": appt,
           "reminders_armed_at": datetime.now(timezone.utc)}
    p = car._progress(row, 2, [72, 24])
    assert p["next_touch_due_at"] == appt - timedelta(hours=72)
    assert p["touches_total"] == 2
    # default windows: first touch is 24h out
    assert car._progress(row, 3)["next_touch_due_at"] == appt - timedelta(hours=24)


def test_booked_inside_the_window_skips_it():
    # booked 2 days out: the 72h touch never had lead time, the 24h one did
    appt = datetime.now(timezone.utc) + timedelta(days=2)
    row = {"reminder_steps_sent": {}, "appointment_at": appt,
           "reminders_armed_at": datetime.now(timezone.utc)}
    assert car._progress(row, 2, [72, 24])["next_touch_due_at"] == appt - timedelta(hours=24)
