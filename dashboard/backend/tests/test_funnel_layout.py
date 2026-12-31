import funnel_layout

DOC = ('<html><head></head><body><div class="hero"><div class="deal"><div class="deal-prices">'
       '<span class="deal-was">$150</span><span class="deal-now">$49</span><span class="deal-save">SAVE $101</span></div>'
       '<div class="deal-spots">only <b>10 spots</b></div></div><br><a class="btn" href="#">Book</a></div></body></html>')


def test_swaps_price_anchor_for_card():
    out = funnel_layout.apply(DOC)
    assert "deal-was" not in out and "SAVE" not in out and "10 spots" not in out
    assert "<b>Limited time offer</b>" in out and "$49" in out and funnel_layout.MARKER in out


def test_no_limited_time_and_idempotent():
    out = funnel_layout.apply(DOC, limited_time=False)
    assert "<b>Limited time offer</b>" not in out and "st-spots::after" not in out
    assert funnel_layout.apply(out) == out
