"""Pre-visit video builder: template edits, spec limits, step wiring."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "onboarding-agent" / "previsit-video"))

from test_sms_templates_gsm7 import _GSM7

EXAMPLE = Path(__file__).resolve().parents[3] / "onboarding-agent" / "previsit-video" / "spec.example.json"


def test_with_video_line_confirm_goes_before_contact():
    import previsit_build as pb
    body = "Hi {first_name}, you're booked with {business} on {date} at {time}. {contact}"
    out = pb.with_video_line(body, "confirm")
    assert out.endswith("{video_line} {contact}")
    assert pb.with_video_line(out, "confirm") == out  # idempotent


def test_with_video_line_appends_when_no_contact_and_for_reminders():
    import previsit_build as pb
    assert pb.with_video_line("See you soon.", "confirm") == "See you soon. {video_line}"
    assert pb.with_video_line("Reply CONFIRM.  ", "reminder") == "Reply CONFIRM. {video_line}"


def test_edited_templates_stay_gsm7():
    import previsit_build as pb
    import previsit_video as pv
    body = pb.with_video_line("Hi {first_name}, booked on {date}. {contact}", "confirm")
    filled = body.replace("{video_line}", pv.CONFIRM_LINE.format(url="https://x.test/b/abc/video"))
    assert all(ch in _GSM7 or ch in "{}" for ch in filled)


def test_example_spec_passes_limits():
    import compose
    compose._check(json.loads(EXAMPLE.read_text(encoding="utf-8")))


def test_spec_rejects_overflow_and_full_names():
    import compose
    spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    spec["scenes"]["method"]["steps"][0]["title"] = "A step title that is far too long to fit"
    with pytest.raises(compose.SpecError):
        compose._check(spec)
    spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    spec["scenes"]["proof"]["reviews"][0]["name"] = "Max Smith"
    with pytest.raises(compose.SpecError):
        compose._check(spec)


def test_compose_builds_html_from_example():
    import compose
    spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    timings = {n: [3.0] * len(spec["scenes"][n]["say"]) for n in compose.SCENES}
    lay = compose.layout(spec, timings)
    html = compose.build_html(spec, lay)
    assert "window.__timelines" in html and html.count("<audio") == sum(len(v) for v in timings.values())
    assert "Boulder Body Solutions" in html and "{" not in html.split("<style>")[0]


def test_setup_step_registered():
    import setup_steps
    step = next(s for s in setup_steps.STEPS if s["id"] == "previsit_video")
    assert step["action"] == "previsit_video"
