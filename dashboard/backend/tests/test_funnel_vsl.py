import funnel_vsl as fv

PAGE = "<html><head></head><body><section><h1>Hero</h1><a href='/lp/x/book'>Book</a></section></body></html>"


def test_player_goes_after_hero_headline():
    out = fv.inject_block(PAGE, fv.player_html("x"))
    assert out.index("</h1>") < out.index("dg-vsl") < out.index("/lp/x/book")
    assert 'muted autoplay playsinline controls' in out and "/lp/x/vsl.mp4" in out


def test_falls_back_to_body_and_is_idempotent():
    p = "<html><body class='a'><div>no heading</div></body></html>"
    once = fv.inject_block(p, fv.player_html("x"))
    assert once.index("dg-vsl") < once.index("no heading")
    assert fv.inject_block(once, fv.player_html("x")) == once


def test_tracking_uses_valid_events():
    from routers import content_tracking as ct
    html = fv.player_html("x")
    for e in ("play", "progress_25", "progress_50", "progress_75", "complete"):
        assert e in ct._VALID_EVENTS and f'"{e}"' in html


def test_attach_rejects_other_clients_key():
    import asyncio, pytest
    with pytest.raises(ValueError):
        asyncio.run(fv.attach(5, "clients/6/x.mp4"))
