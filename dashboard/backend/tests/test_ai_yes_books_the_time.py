"""A bare "yes" to an either/or time offer must book (and send the pay link), never re-ask
(Dylan, 2026-12-09: a Pinnacle lead said yes three times and never got the link)."""
def test_preamble_has_yes_means_book_rule():
    s = open("response_ai.py", encoding="utf-8").read()
    assert "Never ask the same either/or time question twice" in s
    assert "call propose_appointment right away" in s
