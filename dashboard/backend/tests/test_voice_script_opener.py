"""Voice agent opener rules (Boulder/Pinnacle call review, 2026-12-09): the
opener leads with the issue, not the offer name/price; confused or wrong-person
leads get one soft reminder or a polite exit, never the qualifying questions."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import client_voice_agent as cva  # noqa: E402


def _opener_section() -> str:
    r = cva._VOICE_RULES
    return r[r.index("How the call goes:"):r.index("- Call screener")]


def test_opener_does_not_name_offer_or_price():
    s = " ".join(_opener_section().split())
    assert "I'm reaching out because you put your info in on a <platform>" in s
    assert "form for <offer>" not in s


def test_opener_line_is_verbatim():
    s = " ".join(_opener_section().split())
    assert "WORD FOR WORD" in s
    assert "Hey, it's {{agent_name}} over at {{clinic_name}}. I'm reaching out because you put your info in on a <platform> ad about <issue>. Is that right?" in s


def test_confused_and_wrong_person_rules_present():
    s = _opener_section()
    assert "ask who's calling" in s
    assert "don't remember the form" in s
    assert "mark_not_interested" in s
    assert "never ask what's going on" not in s


def test_react_script_still_builds():
    r = cva._react_rules()
    assert "- Call screener" in r and "How you sound" in r


def test_goodbye_ends_the_call_without_a_second_reply():
    r = cva._VOICE_RULES
    assert "ENDING A CALL" in r and "does NOT get a reply" in r
    assert "you're welcome" in r  # named as the thing not to say
    # the react agent reuses the tail of these rules, so it gets the same ending
    assert "ENDING A CALL" in cva._react_rules()


def test_whos_this_answer_uses_the_same_line():
    s = " ".join(_opener_section().split())
    assert "It's {{agent_name}} over at {{clinic_name}}. I'm reaching out because you put your info in on a <platform> ad about <issue>. Is that right?" in s
