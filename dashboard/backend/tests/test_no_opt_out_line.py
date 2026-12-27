"""Dylan (2026-12-05, again 2026-12-27): the AI agents never write "Reply STOP to opt out".
The reactivation fix missed ad-lead openers, because Pinnacle's saved conversation arc told
the AI to end its first text with it. Now the prompt forbids it for every client and
strip_opt_out() removes it from whatever the model writes. A STOP reply is still honored.
Run (from dashboard/backend): python -m pytest tests/test_no_opt_out_line.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import response_ai as ra  # noqa: E402
from sms_text import strip_opt_out  # noqa: E402


def test_strips_the_line_wherever_the_model_puts_it():
    assert strip_opt_out("Hi Corey, saw your form. What pain brought you in? Reply STOP to opt out.") == \
        "Hi Corey, saw your form. What pain brought you in?"
    assert strip_opt_out("Hi X.\n\nWhat's going on?\n\nReply STOP to opt out.") == "Hi X.\n\nWhat's going on?"
    assert strip_opt_out("Hello (Reply STOP to unsubscribe)") == "Hello"
    assert strip_opt_out("Text STOP to opt-out of these messages.") == ""


def test_does_not_touch_ordinary_text_with_the_word_stop():
    for ok in ("I'll stop by tomorrow", "Does the pain stop when you sit?", "Please stop the pain, reply stop pain"):
        assert strip_opt_out(ok) == ok


def test_every_prompt_forbids_it_even_when_the_client_arc_asks_for_it():
    arc = ["End this first text with exactly: Reply STOP to opt out."]
    p = ra._build_system_prompt("Pinnacle", "ctx", arc, 30, "", "Monday")
    assert "NO OPT-OUT LINE" in p and p.index("NO OPT-OUT LINE") > p.index("Reply STOP to opt out.")


def test_google_review_texts_have_no_opt_out_line():
    import review_campaign as rc
    assert not hasattr(rc, "STOP_LINE")
    for kind, body in rc.MESSAGES.items():
        assert "STOP" not in body, kind
    src = (Path(__file__).resolve().parent.parent / "routers" / "client_portal.py").read_text()
    assert "STOP_LINE" not in src
