"""fbc/fbp/IP/UA captured on the booking page must reach the Conversions API event (Dylan, 2026-12-09:
Boulder event match quality was 3.4/10 for low fbc coverage)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(p):
    return (ROOT / p).read_text(encoding="utf-8")


def test_booking_page_sends_fbc_fbp_with_reserve():
    s = _src("booking_page.py")
    assert '"_fbc"' in s and '"_fbp"' in s
    assert "...UTM, ...FB" in s


def test_reserve_route_passes_signals_and_engine_stores_them():
    assert "signals=" in _src("routers/booking.py")
    e = _src("booking_engine.py")
    assert "signals: dict | None = None" in e and "SET fbc = $2, fbp = $3, client_ip = $4, client_ua = $5" in e


def test_schema_has_signal_columns():
    d = _src("db.py")
    for col in ("fbc", "fbp", "client_ip", "client_ua"):
        assert f"ALTER TABLE bookings ADD COLUMN IF NOT EXISTS {col} TEXT" in d


def test_capi_sends_signals_unhashed():
    m = _src("meta_capi.py")
    assert '"fbc"' in m and "client_ip_address" in m and "client_user_agent" in m
