import funnel_vsl as fv

PAGE = "<html><head></head><body><section><h1>Hero</h1><a href='/lp/x/book'>Book</a></section></body></html>"


def test_player_goes_after_hero_headline_when_no_photo():
    out = fv.inject_page(PAGE, "x")
    assert out.index("</h1>") < out.index("dg-vsl-v") < out.index("/lp/x/book")
    assert 'muted autoplay playsinline controls' in out and "/lp/x/vsl.mp4" in out


def test_video_replaces_the_hero_photo():
    page = '<html><body><div class="hero"><h1>H</h1><div class="pic"><img src="data:image/jpeg;base64,AAA" alt="x"><div class="badge">4.9</div></div></div></body></html>'
    out = fv.inject_page(page, "x")
    assert "<img" not in out and 'class="pic dg-vsl-pic"' in out and "<video" in out
    assert out.count("<video") == 1 and fv.inject_page(out, "x") == out


def test_falls_back_to_body_and_is_idempotent():
    p = "<html><body class='a'><div>no heading</div></body></html>"
    once = fv.inject_page(p, "x")
    assert once.index("dg-vsl-v") < once.index("no heading")
    assert fv.inject_page(once, "x") == once


def test_tracking_uses_valid_events():
    from routers import content_tracking as ct
    html = fv.inject_page(PAGE, "x")
    for e in ("play", "progress_25", "progress_50", "progress_75", "complete"):
        assert e in ct._VALID_EVENTS and f'"{e}"' in html


def test_attach_rejects_other_clients_key():
    import asyncio, pytest
    with pytest.raises(ValueError):
        asyncio.run(fv.attach(5, "clients/6/x.mp4"))


def test_vsl_step_and_job_wiring():
    import setup_steps, vsl_build
    step = next(s for s in setup_steps.STEPS if s["id"] == "funnel_vsl")
    assert step["action"] == "funnel_vsl" and "paid_ads" in step["services"]
    assert all(k.startswith("vsl_") for k in vsl_build.JOB_KINDS)
    import pytest
    with pytest.raises(ValueError):
        vsl_build._check_spec({"kind": "previsit", "scenes": {}})
    vsl_build._check_spec({"kind": "vsl", "beats": []})


def test_worker_routes_vsl_jobs():
    src = open("../../apptset-agent/sms_setter_worker.py", encoding="utf-8").read()
    assert '"vsl_build"' in src and '"vsl_draft"' in src and "funnel-vsl" in src


def test_phone_layout_moves_video_under_headline():
    page = '<html><body><div class="hero"><h1>H</h1><p>sub</p><div class="pic"><img src="x"></div></div></body></html>'
    out = fv.inject_page(page, "x")
    assert "max-width: 899px" in out and 'insertAdjacentElement("afterend", pic)' in out and 'document.querySelector(".hero h1")' in out


def test_landing_pages_query_uses_real_columns():
    """landing_pages has no id column (the first deploy 500'd on ORDER BY id); keep to created_at like client_autosetup."""
    src = open("vsl_build.py", encoding="utf-8").read()
    assert "FROM landing_pages WHERE client_id = $1 ORDER BY id" not in src
