import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import meta_capi


def _sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def test_user_data_is_hashed_and_normalized():
    ud = meta_capi.build_user_data(name="Jane Q Doe", phone="(754) 248-5326", email=" Jane@X.com ", meta_lead_id="123456")
    assert ud["ph"] == [_sha("17542485326")]
    assert ud["em"] == [_sha("jane@x.com")]
    assert ud["fn"] == [_sha("jane")] and ud["ln"] == [_sha("doe")]
    assert ud["lead_id"] == 123456


def test_missing_fields_are_dropped_not_hashed_empty():
    ud = meta_capi.build_user_data(name=None, phone="+17542485326", email=None)
    assert set(ud) == {"ph", "country"}


def test_mode_defaults_to_test_and_rejects_junk(monkeypatch):
    monkeypatch.delenv("META_CAPI_MODE", raising=False)
    assert meta_capi.mode() == "test"
    monkeypatch.setenv("META_CAPI_MODE", "yolo")
    assert meta_capi.mode() == "test"
    monkeypatch.setenv("META_CAPI_MODE", "LIVE")
    assert meta_capi.mode() == "live"
