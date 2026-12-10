"""Pre-visit video: spec.json + timings.json -> a Hyperframes project (index.html).

The look is the "trailhead" composition built for Boulder Body Solutions (2026-12-09): a four-stop
trail (rail at the top) that fills in as the visit unfolds, over contour lines, in the clinic's own
colors. Seven scenes, each timed to its own narration clips, so nothing is hand-timed per client:

  welcome -> talk -> method -> plan -> proof -> address -> close

Usage (normally called by build.py):
  python compose.py <workdir>          # reads spec.json + timings.json, writes index.html (+ hyperframes.json)

spec.json is documented by spec.example.json. timings.json is {"<scene>": [seconds, ...]}, the
length of each narration clip in the scene's `say` list.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

SCENES = ["welcome", "talk", "method", "plan", "proof", "address", "close"]
LEAD = 0.3            # silence before the first word
SEG_GAP = 0.35        # between clips inside a scene
SCENE_GAP = 0.25      # between scenes
TAIL = 1.4            # after the last word
OVERLAP = 0.3         # scenes cross-fade

# Hard limits so nothing overflows the cards (Hyperframes inspect also checks).
LIMITS = {
    "welcome.title": 40, "welcome.chip": 34, "talk.title": 40, "talk.tag": 34,
    "talk.chips": 44, "method.chip": 34, "method.step.title": 24, "method.step.plain": 56,
    "plan.title": 44, "plan.chips": 10, "proof.quote": 150, "proof.name": 20,
    "proof.badge.title": 24, "proof.badge.sub": 36, "close.bubble1": 34, "close.bubble2": 70,
    "close.button": 16, "close.sign": 18, "brand.chip": 34,
}


class SpecError(ValueError):
    pass


def _e(s: str) -> str:
    return html.escape(s or "", quote=True)


def _br(s: str) -> str:
    """Escape, but keep the <br> line breaks the spec uses in titles."""
    return "<br>".join(_e(p) for p in (s or "").split("<br>"))


def _check(spec: dict) -> None:
    def need(cond, msg):
        if not cond:
            raise SpecError(msg)

    sc = spec.get("scenes") or {}
    for name in SCENES:
        need(name in sc, f"scenes.{name} missing")
        say = sc[name].get("say")
        need(isinstance(say, list) and say and all(isinstance(x, str) and x.strip() for x in say),
             f"scenes.{name}.say must be a non-empty list of lines")

    def lim(key, val):
        n = len((val or "").replace("<br>", " "))
        need(n <= LIMITS[key], f"{key} is {n} characters, the card fits {LIMITS[key]}: '{val}'")

    lim("welcome.title", sc["welcome"].get("title")); lim("welcome.chip", sc["welcome"].get("chip"))
    lim("talk.title", sc["talk"].get("title")); lim("talk.tag", sc["talk"].get("tag"))
    for c in sc["talk"].get("chips") or []:
        lim("talk.chips", c)
    lim("method.chip", sc["method"].get("chip"))
    steps = sc["method"].get("steps") or []
    need(len(steps) == 2, "scenes.method.steps needs exactly 2 steps")
    for s in steps:
        lim("method.step.title", s.get("title")); lim("method.step.plain", s.get("plain"))
    lim("plan.title", sc["plan"].get("title"))
    need(len(sc["plan"].get("chips") or []) == 4, "scenes.plan.chips needs exactly 4 chips")
    for c in sc["plan"]["chips"]:
        lim("plan.chips", c)
    revs = sc["proof"].get("reviews") or []
    need(1 <= len(revs) <= 2, "scenes.proof.reviews needs 1 or 2 real reviews")
    for r in revs:
        lim("proof.quote", r.get("quote")); lim("proof.name", r.get("name"))
        need(" " not in (r.get("name") or "x").strip(), f"review name must be a first name only: {r.get('name')}")
    b = sc["proof"].get("badge")
    if b:
        lim("proof.badge.title", b.get("title")); lim("proof.badge.sub", b.get("sub"))
    lim("close.bubble1", sc["close"].get("bubble1")); lim("close.bubble2", sc["close"].get("bubble2"))
    lim("close.button", sc["close"].get("button")); lim("close.sign", sc["close"].get("sign"))
    need(len(spec.get("trail") or []) == 4, "trail needs exactly 4 labels")
    need(spec.get("address", {}).get("street"), "address.street missing")


def layout(spec: dict, timings: dict) -> dict:
    """Absolute times for every clip and scene."""
    t = LEAD
    scenes = {}
    for name in SCENES:
        durs = timings[name]
        n = len(spec["scenes"][name]["say"])
        if len(durs) != n:
            raise SpecError(f"timings.{name} has {len(durs)} clips, spec has {n} lines")
        starts = []
        for d in durs:
            starts.append(round(t, 2))
            t += d + SEG_GAP
        end = starts[-1] + durs[-1]
        scenes[name] = {"clips": [{"start": s, "dur": d} for s, d in zip(starts, durs)],
                        "t0": max(0.0, round(starts[0] - LEAD, 2)),
                        "t1": round(end + (TAIL if name == "close" else SCENE_GAP + OVERLAP), 2)}
        t = end + SCENE_GAP
    total = scenes["close"]["t1"]
    return {"scenes": scenes, "total": round(total, 2)}


def build_html(spec: dict, lay: dict) -> str:
    sc = spec["scenes"]
    b = spec["brand"]
    a = spec["assets"]
    addr = spec["address"]
    who = spec["who"]
    trail = spec["trail"]
    L = lay["scenes"]
    total = lay["total"]

    def seg(name, i):
        """Start of narration clip i in a scene (later reveals clamp to the last clip + a beat)."""
        c = L[name]["clips"]
        if i < len(c):
            return c[i]["start"]
        return round(c[-1]["start"] + 0.9 * (i - len(c) + 1), 2)

    def word_at(name, frac):
        c = L[name]["clips"][0]
        return round(c["start"] + c["dur"] * frac, 2)

    stop_t = {  # the rail lights as each stop is reached
        1: seg("talk", 0) + 0.6,
        2: seg("method", 1) + 0.2,
        3: seg("method", 2) + 0.2,
        4: seg("plan", 0) + 0.4,
    }
    page_t = [(L[n]["t0"] + 0.1, f"{i + 1:02d}") for i, n in enumerate(SCENES)]

    revs = sc["proof"]["reviews"]
    badge = sc["proof"].get("badge")
    steps = sc["method"]["steps"]
    talk_chips = sc["talk"].get("chips") or []

    def quote_size(q):
        n = len(q)
        return 54 if n <= 60 else 50 if n <= 100 else 44 if n <= 130 else 40

    rev_cards = "".join(
        f'<div class="card" id="s5r{i}" style="position:relative;width:920px;margin-bottom:36px">'
        f'<div class="stars" id="s5stars{i}"></div>'
        f'<div class="quote" style="font-size:{quote_size(r["quote"])}px;margin-top:26px">&ldquo;{_e(r["quote"])}&rdquo;</div>'
        f'<div class="who mono" style="margin-top:22px">{_e(r["name"])} &middot; Patient review</div></div>'
        for i, r in enumerate(revs))

    badge_html = ""
    if badge:
        photo = (f'<div class="photo" id="s5plaque" style="left:0;top:1110px;width:200px;height:250px;border-width:3px">'
                 f'<img src="assets/{_e(a["badge"])}" /></div>') if a.get("badge") else ""
        left = 236 if photo else 0
        badge_html = (photo + f'<div id="s5award" style="position:absolute;left:{left}px;top:1128px;width:{920 - left}px">'
                      f'<div style="font-size:44px;font-weight:900;line-height:1.05">{_e(badge["title"])}</div>'
                      f'<div style="font-size:44px;font-weight:900;line-height:1.05;margin-top:8px">{_e(badge["sub"])}</div>'
                      f'<div class="mono" style="font-size:20px;font-weight:700;color:var(--muted);margin-top:18px">'
                      f'{_e(badge.get("note") or "Real patient reviews")}</div></div>')

    talk_chip_html = "".join(
        f'<div class="chip {"light" if i == 0 else ""}" id="s2c{i}" style="left:36px;top:{1150 + i * 110}px">{_e(c)}</div>'
        for i, c in enumerate(talk_chips[:2]))

    audio = ""
    n = 0
    for name in SCENES:
        for i, c in enumerate(L[name]["clips"]):
            audio += (f'<audio id="v{n}" src="voice/{name}_{i}.wav" data-start="{c["start"]}" '
                      f'data-duration="{c["dur"]}" data-track-index="{20 + n}" data-volume="1"></audio>\n  ')
            n += 1

    def scene_open(name, idx, track):
        t0, t1 = L[name]["t0"], L[name]["t1"]
        return (f'<section id="s{idx}" class="scene clip" data-start="{t0}" data-duration="{round(t1 - t0, 2)}" '
                f'data-track-index="{track}">')

    stops_html = ""
    xs = [0, 290, 582, 874]
    for i, x in enumerate(xs):
        label_style = f"left:{x - 4}px" if i < 3 else "left:868px;text-align:right;width:112px;margin-left:0"
        stops_html += (f'<div class="stop" id="stop{i + 1}" style="left:{x}px"></div>'
                       f'<div class="stopLabel mono" style="{label_style}">{_e(trail[i])}</div>')

    close = sc["close"]
    html_doc = f"""<!doctype html>
<html lang="en" data-resolution="portrait">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1080, height=1920" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
  :root {{
    --bg: {b['bg']}; --panel: {b['panel']}; --ink: {b['ink']}; --muted: {b['muted']};
    --accent: {b['accent']}; --accent-soft: {b['accent_soft']}; --line: {b['line']};
  }}
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: var(--bg); }}
  body {{ font-family: 'Montserrat', sans-serif; color: var(--ink); }}
  #root {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; }}
  .mono {{ font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.08em; text-transform: uppercase; }}
  #bgfill {{ position: absolute; inset: 0; background: var(--bg); }}
  #contours {{ position: absolute; inset: -60px; width: 1200px; height: 2040px; }}
  #glowA {{ position: absolute; left: -260px; top: 1180px; width: 900px; height: 900px; border-radius: 50%;
           background: radial-gradient(circle, color-mix(in srgb, var(--accent-soft) 55%, transparent) 0%, transparent 68%); }}
  #glowB {{ position: absolute; right: -300px; top: 120px; width: 900px; height: 900px; border-radius: 50%;
           background: radial-gradient(circle, color-mix(in srgb, var(--accent) 20%, transparent) 0%, transparent 68%); }}
  #grain {{ position: absolute; inset: 0; opacity: 0.5; mix-blend-mode: multiply; pointer-events: none;
           background-image: repeating-linear-gradient(0deg, rgba(10,37,54,0.025) 0 2px, rgba(0,0,0,0) 2px 5px); }}
  #topbar {{ position: absolute; left: 80px; right: 80px; top: 74px; height: 76px; display: flex; justify-content: space-between; align-items: center; }}
  #logo {{ height: 76px; width: auto; max-width: 560px; object-fit: contain; object-position: left center; }}
  #pager {{ font-size: 20px; font-weight: 700; color: var(--muted); text-align: right; line-height: 1.5; }}
  #pager b {{ color: var(--ink); font-size: 28px; }}
  #rail {{ position: absolute; left: 80px; top: 196px; width: 920px; height: 90px; }}
  #railTrack {{ position: absolute; left: 14px; width: 900px; top: 14px; height: 4px; background: var(--line); border-radius: 2px; }}
  #railFill {{ position: absolute; left: 14px; width: 900px; top: 14px; height: 4px; background: var(--accent); border-radius: 2px; transform-origin: left center; }}
  .stop {{ position: absolute; top: 0; width: 32px; height: 32px; border-radius: 50%; background: var(--bg); border: 4px solid var(--line); }}
  .stopLabel {{ position: absolute; top: 44px; font-size: 20px; font-weight: 700; color: var(--muted); width: 140px; }}
  #botbar {{ position: absolute; left: 80px; right: 80px; top: 1806px; height: 44px; border-top: 3px solid var(--ink); padding-top: 14px;
            font-size: 20px; font-weight: 400; color: var(--muted); display: flex; justify-content: space-between; }}
  .scene {{ position: absolute; inset: 0; opacity: 0; }}
  .zone {{ position: absolute; left: 80px; right: 80px; top: 330px; height: 1420px; }}
  h1, h2 {{ font-weight: 900; line-height: 0.98; letter-spacing: -0.02em; }}
  .h-xl {{ font-size: 118px; }} .h-lg {{ font-size: 96px; }}
  .ghost {{ position: absolute; right: -10px; top: -90px; font-size: 520px; font-weight: 900; color: var(--accent); opacity: 0.12; line-height: 1; letter-spacing: -0.06em; }}
  .photo {{ position: absolute; overflow: hidden; border-radius: 28px; border: 4px solid var(--ink); background: #ccc; }}
  .photo img {{ position: absolute; width: 100%; height: 100%; object-fit: cover; }}
  .offset {{ position: absolute; border-radius: 28px; background: var(--accent); }}
  .chip {{ position: absolute; display: inline-block; padding: 14px 24px; border-radius: 999px; background: var(--ink); color: var(--panel); font-size: 24px; font-weight: 700; white-space: nowrap; }}
  .chip.light {{ background: var(--panel); color: var(--ink); border: 3px solid var(--ink); }}
  .tag {{ position: absolute; font-size: 22px; font-weight: 700; color: var(--accent); }}
  .rule {{ position: absolute; height: 4px; background: var(--ink); transform-origin: left center; }}
  .card {{ position: absolute; background: var(--panel); border: 4px solid var(--ink); border-radius: 28px; padding: 44px 48px; box-shadow: 14px 14px 0 var(--accent); }}
  .num {{ font-size: 26px; font-weight: 700; color: var(--accent); }}
  .stars {{ display: flex; gap: 8px; }}
  .quote {{ font-weight: 700; line-height: 1.22; letter-spacing: -0.01em; }}
  .who {{ font-size: 24px; font-weight: 700; color: var(--muted); }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-width="1080" data-height="1920" data-duration="{total}">

  <div id="bgfill"></div>
  <div id="glowA"></div><div id="glowB"></div>
  <svg id="contours" data-layout-allow-overflow viewBox="0 0 1200 2040" fill="none" stroke="{b['line']}" stroke-width="2.5"></svg>
  <div id="grain"></div>

  <div id="topbar">
    <img id="logo" src="assets/{_e(a['logo'])}" alt="{_e(b['name'])}" />
    <div id="pager" class="mono">Visit guide<br><b id="pgNum">01</b> / 07</div>
  </div>
  <div id="rail">
    <div id="railTrack"></div><div id="railFill"></div>
    {stops_html}
  </div>
  <div id="botbar" class="mono"><span>{_e(b['name'])}</span><span>{_e(addr.get('bar') or addr['street'])}</span></div>

  <!-- 1 welcome -->
  {scene_open('welcome', 1, 1)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s1ghost">01</div>
      <div class="tag mono" id="s1tag" style="left:0;top:0">What to expect</div>
      <div class="rule" id="s1rule" style="left:0;top:48px;width:300px"></div>
      <h1 class="h-xl" id="s1h" style="position:absolute;left:0;top:90px;width:920px">{_br(sc['welcome']['title'])}</h1>
      <div class="offset" id="s1off" style="left:30px;top:500px;width:920px;height:860px"></div>
      <div class="photo" id="s1photo" style="left:0;top:470px;width:920px;height:860px"><img data-layout-allow-overflow src="assets/{_e(a['hero'])}" style="object-position:{_e(a.get('hero_pos') or '50% 30%')}" /></div>
      <div class="chip" id="s1chip" style="left:36px;top:1250px">{_e(sc['welcome']['chip'])}</div>
    </div>
  </section>

  <!-- 2 talk -->
  {scene_open('talk', 2, 2)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s2ghost">02</div>
      <div class="tag mono" id="s2tag" style="left:0;top:0">{_e(sc['talk']['tag'])}</div>
      <div class="rule" id="s2rule" style="left:0;top:48px;width:300px"></div>
      <h2 class="h-lg" id="s2h" style="position:absolute;left:0;top:90px;width:920px">{_br(sc['talk']['title'])}</h2>
      <div class="offset" id="s2off" style="left:30px;top:480px;width:920px;height:760px"></div>
      <div class="photo" id="s2photo" style="left:0;top:450px;width:920px;height:760px"><img data-layout-allow-overflow id="s2img" src="assets/{_e(a['talk'])}" style="object-position:{_e(a.get('talk_pos') or '50% 20%')};transform-origin:40% 20%" /></div>
      {talk_chip_html}
    </div>
  </section>

  <!-- 3 method -->
  {scene_open('method', 3, 3)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s3ghost">03</div>
      <div class="tag mono" id="s3tag" style="left:0;top:0">{_e(sc['method'].get('tag') or 'Stops 2 & 3')}</div>
      <div class="rule" id="s3rule" style="left:0;top:48px;width:300px"></div>
      <div class="offset" id="s3off" style="left:30px;top:120px;width:920px;height:520px"></div>
      <div class="photo" id="s3photo" style="left:0;top:90px;width:920px;height:520px"><img data-layout-allow-overflow id="s3img" src="assets/{_e(a['method'])}" style="object-position:{_e(a.get('method_pos') or '50% 50%')};transform-origin:{_e(a.get('method_pos') or '50% 50%')}" /></div>
      <div class="chip" id="s3mat" style="left:36px;top:520px">{_e(sc['method']['chip'])}</div>
      <div class="card" id="s3c1" style="left:0;top:700px;width:920px;height:250px;padding:34px 48px">
        <div class="num mono">{_e(steps[0].get('label') or 'Stop 2')}</div>
        <h2 style="font-size:60px;margin-top:10px">{_e(steps[0]['title'])}</h2>
        <div id="s3plain" style="font-size:30px;font-weight:400;color:var(--muted);margin-top:12px;line-height:1.2">{_e(steps[0]['plain'])}</div>
      </div>
      <div class="card" id="s3c2" style="left:0;top:1030px;width:920px;height:250px;padding:34px 48px">
        <div class="num mono">{_e(steps[1].get('label') or 'Stop 3')}</div>
        <h2 style="font-size:60px;margin-top:10px">{_e(steps[1]['title'])}</h2>
        <div style="font-size:30px;font-weight:400;color:var(--muted);margin-top:12px;line-height:1.2">{_e(steps[1]['plain'])}</div>
      </div>
    </div>
  </section>

  <!-- 4 plan -->
  {scene_open('plan', 4, 4)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s4ghost">04</div>
      <div class="tag mono" id="s4tag" style="left:0;top:0">Stop 4 &middot; Your plan</div>
      <div class="rule" id="s4rule" style="left:0;top:48px;width:300px"></div>
      <h2 class="h-xl" id="s4h" style="position:absolute;left:0;top:300px;width:920px">{_br(sc['plan']['title'])}</h2>
      <svg id="s4check" style="position:absolute;left:0;top:1010px" width="260" height="260" viewBox="0 0 260 260" fill="none">
        <circle id="s4circ" cx="130" cy="130" r="112" stroke="{b['ink']}" stroke-width="10" />
        <path id="s4tick" d="M72 134 L112 174 L190 90" stroke="{b['accent']}" stroke-width="18" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
      <div class="chip light" id="s4c0" style="left:320px;top:1060px">{_e(sc['plan']['chips'][0])}</div>
      <div class="chip light" id="s4c1" style="left:320px;top:1150px">{_e(sc['plan']['chips'][1])}</div>
      <div class="chip light" id="s4c2" style="left:470px;top:1060px">{_e(sc['plan']['chips'][2])}</div>
      <div class="chip light" id="s4c3" style="left:470px;top:1150px">{_e(sc['plan']['chips'][3])}</div>
    </div>
  </section>

  <!-- 5 proof -->
  {scene_open('proof', 5, 5)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s5ghost">05</div>
      <div class="tag mono" id="s5tag" style="left:0;top:0">Patients say it like this</div>
      <div class="rule" id="s5rule" style="left:0;top:48px;width:300px"></div>
      <div id="s5cards" style="position:absolute;left:0;top:110px;width:920px">{rev_cards}</div>
      {badge_html}
    </div>
  </section>

  <!-- 6 address -->
  {scene_open('address', 6, 6)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s6ghost">06</div>
      <div class="tag mono" id="s6tag" style="left:0;top:0">Find us</div>
      <div class="rule" id="s6rule" style="left:0;top:48px;width:300px"></div>
      <svg id="s6pin" style="position:absolute;left:0;top:130px" width="920" height="560" viewBox="0 0 920 560" fill="none">
        <circle id="s6r1" cx="460" cy="360" r="190" stroke="{b['accent_soft']}" stroke-width="5" />
        <circle id="s6r2" cx="460" cy="360" r="130" stroke="{b['accent']}" stroke-width="5" />
        <circle id="s6r3" cx="460" cy="360" r="70" stroke="{b['ink']}" stroke-width="5" />
        <path id="s6drop" d="M460 40 C 380 40 330 100 330 170 C 330 260 460 360 460 360 C 460 360 590 260 590 170 C 590 100 540 40 460 40 Z" fill="{b['accent']}" stroke="{b['ink']}" stroke-width="8" />
        <circle cx="460" cy="168" r="46" fill="{b['panel']}" stroke="{b['ink']}" stroke-width="8" />
      </svg>
      <h2 class="h-lg" id="s6a" style="position:absolute;left:0;top:760px;width:920px;font-size:{80 if len(addr['street']) > 20 else 92}px">{_e(addr['street'])}</h2>
      <div id="s6b" style="position:absolute;left:0;top:880px;font-size:64px;font-weight:700;line-height:1.1;width:920px">{_br(addr.get('line2') or '')}</div>
      {f'<div class="chip" id="s6chip" style="left:0;top:1150px">{_e(addr["chip"])}</div>' if addr.get('chip') else ''}
    </div>
  </section>

  <!-- 7 close -->
  {scene_open('close', 7, 7)}
    <div class="zone">
      <div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="s7ghost">07</div>
      <div class="tag mono" id="s7tag" style="left:0;top:0">If anything changes</div>
      <div class="rule" id="s7rule" style="left:0;top:48px;width:300px"></div>
      <div id="s7phone" style="position:absolute;left:0;top:110px;width:540px;height:1060px;border:6px solid var(--ink);border-radius:56px;background:var(--panel);box-shadow:16px 16px 0 var(--accent)">
        <div style="position:absolute;left:190px;top:22px;width:150px;height:14px;border-radius:7px;background:var(--ink)"></div>
        <div class="mono" style="position:absolute;left:36px;top:78px;font-size:20px;font-weight:700;color:var(--muted)">{_e(b['name'])}</div>
        <div id="s7b1" style="position:absolute;left:36px;top:150px;width:420px;padding:26px 30px;border-radius:30px 30px 30px 8px;background:{b['line']}55;font-size:30px;font-weight:700;line-height:1.25">{_e(close['bubble1'])}</div>
        <div id="s7b2" style="position:absolute;left:36px;top:380px;width:440px;padding:26px 30px;border-radius:30px 30px 30px 8px;background:{b['line']}55;font-size:30px;font-weight:700;line-height:1.25">{_e(close['bubble2'])}</div>
        <div id="s7btn" style="position:absolute;left:36px;top:690px;padding:20px 34px;border-radius:999px;background:var(--accent);color:#fff;font-size:28px;font-weight:700">{_e(close['button'])}</div>
      </div>
      <div id="s7see" style="position:absolute;left:600px;top:260px;width:330px">
        <h2 style="font-size:84px">{_e(close['sign'])}</h2>
      </div>
      <img id="s7mark" src="assets/{_e(a.get('logo_close') or a['logo'])}" style="position:absolute;left:600px;top:700px;width:320px;height:64px;object-fit:contain;object-position:left center" />
      <div class="chip" id="s7chip" style="left:600px;top:810px;font-size:22px">{_e(who['name'])}</div>
    </div>
  </section>

  {audio}
</div>

<script>
window.__timelines = window.__timelines || {{}};
(function () {{
  const tl = gsap.timeline({{ paused: true }});
  const NS = "http://www.w3.org/2000/svg";
  const TOTAL = {total};

  const svg = document.getElementById("contours");
  const g = document.createElementNS(NS, "g"); svg.appendChild(g);
  [{{ cx: 980, cy: 330, n: 9, r0: 90, dr: 62 }}, {{ cx: 160, cy: 1560, n: 11, r0: 80, dr: 66 }}].forEach((rg) => {{
    for (let i = 0; i < rg.n; i++) {{
      const r = rg.r0 + i * rg.dr, pts = [];
      for (let k = 0; k <= 72; k++) {{
        const a = (k / 72) * Math.PI * 2;
        const w = 1 + 0.10 * Math.sin(a * 3 + i * 0.7) + 0.05 * Math.sin(a * 5 - i * 0.4);
        pts.push([rg.cx + Math.cos(a) * r * w * 1.15, rg.cy + Math.sin(a) * r * w * 0.85]);
      }}
      const p = document.createElementNS(NS, "path");
      p.setAttribute("d", "M" + pts.map((q) => q[0].toFixed(1) + " " + q[1].toFixed(1)).join(" L") + " Z");
      p.setAttribute("opacity", (0.35 + 0.4 * (1 - i / rg.n)).toFixed(2));
      g.appendChild(p);
    }}
  }});
  tl.fromTo(g, {{ x: 0, y: 0 }}, {{ x: -34, y: 26, duration: TOTAL, ease: "none" }}, 0);
  tl.fromTo("#glowA", {{ scale: 1 }}, {{ scale: 1.18, duration: TOTAL / 2, ease: "sine.inOut" }}, 0);
  tl.to("#glowA", {{ scale: 1, duration: TOTAL / 2, ease: "sine.inOut" }}, TOTAL / 2);
  tl.fromTo("#glowB", {{ scale: 1.1 }}, {{ scale: 0.92, duration: TOTAL - 0.5, ease: "sine.inOut" }}, 0);

  function stars(id) {{
    const el = document.getElementById(id);
    if (!el) return;
    for (let i = 0; i < 5; i++) {{
      const s = document.createElementNS(NS, "svg");
      s.setAttribute("width", "44"); s.setAttribute("height", "44"); s.setAttribute("viewBox", "0 0 24 24");
      s.innerHTML = '<path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3 6.1 20.6l1.3-6.6L2.5 9.4l6.6-.8z" fill="{b['accent']}" stroke="{b['ink']}" stroke-width="1.4" stroke-linejoin="round"/>';
      el.appendChild(s);
    }}
  }}
  {''.join(f'stars("s5stars{i}");' for i in range(len(revs)))}

  const pages = {json.dumps([[round(t, 2), n] for t, n in page_t])};
  pages.forEach(([t, n]) => tl.call(() => {{ document.getElementById("pgNum").textContent = n; }}, null, t));
  const lit = (id, t) => tl.to(id, {{ backgroundColor: "{b['accent']}", borderColor: "{b['ink']}", scale: 1.25, duration: 0.4, ease: "back.out(2.4)" }}, t);
  tl.set("#railFill", {{ scaleX: 0 }}, 0);
  tl.fromTo("#rail", {{ opacity: 0, y: -16 }}, {{ opacity: 1, y: 0, duration: 0.6, ease: "power2.out" }}, 0.5);
  lit("#stop1", {stop_t[1]:.2f});
  tl.to("#railFill", {{ scaleX: 0.33, duration: 1.2, ease: "power2.inOut" }}, {max(0.0, stop_t[2] - 1.0):.2f});
  lit("#stop2", {stop_t[2]:.2f});
  tl.to("#railFill", {{ scaleX: 0.66, duration: 1.2, ease: "power2.inOut" }}, {max(0.0, stop_t[3] - 1.0):.2f});
  lit("#stop3", {stop_t[3]:.2f});
  tl.to("#railFill", {{ scaleX: 1, duration: 1.2, ease: "power2.inOut" }}, {max(0.0, stop_t[4] - 1.0):.2f});
  lit("#stop4", {stop_t[4]:.2f});
  tl.fromTo("#topbar", {{ opacity: 0, y: -20 }}, {{ opacity: 1, y: 0, duration: 0.6, ease: "power3.out" }}, 0.1);
  tl.fromTo("#botbar", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.6, ease: "power2.out" }}, 0.4);

  const fadeScene = (id, t0, dur, outDur = 0.4) => {{
    tl.fromTo(id, {{ opacity: 0 }}, {{ opacity: 1, duration: 0.4, ease: "power1.out" }}, t0);
    tl.to(id, {{ opacity: 0, duration: outDur, ease: "power1.in" }}, t0 + dur - outDur);
  }};
  const intro = (p, t) => {{
    tl.fromTo(p + "ghost", {{ x: 80, opacity: 0 }}, {{ x: 0, opacity: 0.12, duration: 1.1, ease: "power3.out" }}, t);
    tl.fromTo(p + "tag", {{ x: -30, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.5, ease: "power3.out" }}, t + 0.1);
    tl.fromTo(p + "rule", {{ scaleX: 0 }}, {{ scaleX: 1, duration: 0.7, ease: "expo.out" }}, t + 0.15);
  }};
  const photoIn = (p, t, from) => {{
    tl.fromTo(p + "off", {{ x: -40, y: -40, opacity: 0 }}, {{ x: 0, y: 0, opacity: 1, duration: 0.7, ease: "power3.out" }}, t);
    tl.fromTo(p + "photo", from || {{ y: 70, opacity: 0, scale: 0.96 }}, {{ y: 0, x: 0, opacity: 1, scale: 1, duration: 0.8, ease: "expo.out" }}, t + 0.1);
  }};

  // 1 welcome
  fadeScene("#s1", {L['welcome']['t0']}, {round(L['welcome']['t1'] - L['welcome']['t0'], 2)});
  intro("#s1", {L['welcome']['t0'] + 0.2:.2f});
  tl.fromTo("#s1h", {{ y: 60, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.9, ease: "power4.out" }}, {L['welcome']['t0'] + 0.5:.2f});
  photoIn("#s1", {L['welcome']['t0'] + 1.0:.2f});
  tl.fromTo("#s1chip", {{ x: -60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.6, ease: "back.out(1.6)" }}, {L['welcome']['t0'] + 2.0:.2f});
  tl.fromTo("#s1photo img", {{ scale: 1.0 }}, {{ scale: 1.1, duration: {round(L['welcome']['t1'] - L['welcome']['t0'] - 1.0, 2)}, ease: "none" }}, {L['welcome']['t0'] + 1.0:.2f});

  // 2 talk
  fadeScene("#s2", {L['talk']['t0']}, {round(L['talk']['t1'] - L['talk']['t0'], 2)});
  intro("#s2", {L['talk']['t0'] + 0.2:.2f});
  tl.fromTo("#s2h", {{ x: -70, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.8, ease: "power3.out" }}, {L['talk']['t0'] + 0.5:.2f});
  photoIn("#s2", {L['talk']['t0'] + 1.0:.2f}, {{ x: 90, opacity: 0, scale: 0.97 }});
  tl.fromTo("#s2img", {{ scale: 1.0 }}, {{ scale: 1.16, duration: {round(L['talk']['t1'] - L['talk']['t0'] - 1.0, 2)}, ease: "none" }}, {L['talk']['t0'] + 1.0:.2f});
  {''.join(f'tl.fromTo("#s2c{i}", {{ y: 40, opacity: 0, rotation: {-3 if i == 0 else 2} }}, {{ y: 0, opacity: 1, rotation: 0, duration: 0.55, ease: "back.out(1.8)" }}, {seg("talk", i + (0 if len(L["talk"]["clips"]) > 1 else 0)) + (0.9 if i == 0 and len(L["talk"]["clips"]) == 1 else 0.2 if i == 0 else 0.4) + (1.8 if i == 1 and len(L["talk"]["clips"]) == 1 else 0):.2f});' for i in range(len(talk_chips[:2])))}

  // 3 method
  fadeScene("#s3", {L['method']['t0']}, {round(L['method']['t1'] - L['method']['t0'], 2)});
  intro("#s3", {L['method']['t0'] + 0.2:.2f});
  photoIn("#s3", {L['method']['t0'] + 0.5:.2f}, {{ y: -60, opacity: 0, scale: 0.97 }});
  tl.fromTo("#s3img", {{ scale: 1.5 }}, {{ scale: 1.75, duration: {round(L['method']['t1'] - L['method']['t0'] - 0.5, 2)}, ease: "none" }}, {L['method']['t0'] + 0.5:.2f});
  tl.fromTo("#s3mat", {{ x: -60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.6, ease: "back.out(1.6)" }}, {seg('method', 0) + 0.6:.2f});
  tl.fromTo("#s3c1", {{ x: 120, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.8, ease: "expo.out" }}, {seg('method', 1):.2f});
  tl.fromTo("#s3plain", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.6, ease: "power2.out" }}, {seg('method', 1) + 0.6:.2f});
  tl.fromTo("#s3c2", {{ x: 120, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.8, ease: "expo.out" }}, {seg('method', 2):.2f});

  // 4 plan
  fadeScene("#s4", {L['plan']['t0']}, {round(L['plan']['t1'] - L['plan']['t0'], 2)});
  intro("#s4", {L['plan']['t0'] + 0.2:.2f});
  tl.fromTo("#s4h", {{ y: 70, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.9, ease: "power4.out" }}, {L['plan']['t0'] + 0.4:.2f});
  tl.fromTo("#s4circ", {{ strokeDasharray: 705, strokeDashoffset: 705 }}, {{ strokeDashoffset: 0, duration: 0.7, ease: "power2.inOut" }}, {L['plan']['t0'] + 0.8:.2f});
  tl.fromTo("#s4tick", {{ strokeDasharray: 200, strokeDashoffset: 200 }}, {{ strokeDashoffset: 0, duration: 0.45, ease: "power2.out" }}, {L['plan']['t0'] + 1.4:.2f});
  [0, 1, 2, 3].forEach((i) => tl.fromTo("#s4c" + i, {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.4, ease: "back.out(2)" }}, {L['plan']['t0'] + 1.2:.2f} + i * 0.16));

  // 5 proof (one review card per narration clip after the lead-in)
  fadeScene("#s5", {L['proof']['t0']}, {round(L['proof']['t1'] - L['proof']['t0'], 2)});
  intro("#s5", {L['proof']['t0'] + 0.2:.2f});
  {''.join(f'tl.fromTo("#s5r{i}", {{ y: 90, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.8, ease: "expo.out" }}, {seg("proof", i + 1):.2f}); tl.fromTo("#s5stars{i} svg", {{ scale: 0, rotation: -40 }}, {{ scale: 1, rotation: 0, duration: 0.35, ease: "back.out(2.4)", stagger: 0.07 }}, {seg("proof", i + 1) + 0.4:.2f});' for i in range(len(revs)))}
  {f'tl.fromTo("#s5plaque", {{ x: -60, opacity: 0, rotation: -6 }}, {{ x: 0, opacity: 1, rotation: 0, duration: 0.7, ease: "back.out(1.5)" }}, {seg("proof", len(revs) + 1):.2f});' if badge and a.get('badge') else ''}
  {f'tl.fromTo("#s5award", {{ x: 60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.7, ease: "power3.out" }}, {seg("proof", len(revs) + 1) + 0.25:.2f});' if badge else ''}

  // 6 address
  fadeScene("#s6", {L['address']['t0']}, {round(L['address']['t1'] - L['address']['t0'], 2)});
  intro("#s6", {L['address']['t0'] + 0.2:.2f});
  tl.fromTo("#s6drop", {{ y: -120, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.7, ease: "bounce.out" }}, {L['address']['t0'] + 0.5:.2f});
  ["#s6r3", "#s6r2", "#s6r1"].forEach((id, i) => {{
    tl.fromTo(id, {{ scale: 0.2, opacity: 0, transformOrigin: "460px 360px" }}, {{ scale: 1, opacity: 1, duration: 0.7, ease: "power3.out", transformOrigin: "460px 360px" }}, {L['address']['t0'] + 1.0:.2f} + i * 0.2);
  }});
  tl.fromTo("#s6a", {{ x: -60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.7, ease: "power3.out" }}, {L['address']['t0'] + 1.1:.2f});
  tl.fromTo("#s6b", {{ x: -60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.7, ease: "power3.out" }}, {L['address']['t0'] + 1.5:.2f});
  {f'tl.fromTo("#s6chip", {{ y: 40, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.5, ease: "back.out(1.6)" }}, {L["address"]["t0"] + 2.4:.2f});' if addr.get('chip') else ''}

  // 7 close
  fadeScene("#s7", {L['close']['t0']}, {round(L['close']['t1'] - L['close']['t0'], 2)}, 0.6);
  intro("#s7", {L['close']['t0'] + 0.2:.2f});
  tl.fromTo("#s7phone", {{ y: 110, opacity: 0, rotation: 3 }}, {{ y: 0, opacity: 1, rotation: 0, duration: 0.9, ease: "expo.out" }}, {L['close']['t0'] + 0.5:.2f});
  tl.fromTo("#s7b1", {{ x: -40, opacity: 0, scale: 0.92 }}, {{ x: 0, opacity: 1, scale: 1, duration: 0.5, ease: "back.out(1.7)" }}, {L['close']['t0'] + 1.2:.2f});
  tl.fromTo("#s7b2", {{ x: -40, opacity: 0, scale: 0.92 }}, {{ x: 0, opacity: 1, scale: 1, duration: 0.5, ease: "back.out(1.7)" }}, {L['close']['t0'] + 1.9:.2f});
  tl.fromTo("#s7btn", {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.5, ease: "back.out(1.7)" }}, {L['close']['t0'] + 2.6:.2f});
  tl.to("#s7btn", {{ scale: 1.08, duration: 0.25, ease: "power2.out" }}, {L['close']['t0'] + 3.2:.2f});
  tl.to("#s7btn", {{ scale: 1, duration: 0.3, ease: "power2.in" }}, {L['close']['t0'] + 3.45:.2f});
  tl.fromTo("#s7see", {{ x: 70, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.8, ease: "power3.out" }}, {seg('close', len(L['close']['clips']) - 1):.2f});
  tl.fromTo("#s7mark", {{ scale: 0.4, opacity: 0, rotation: -20 }}, {{ scale: 1, opacity: 1, rotation: 0, duration: 0.8, ease: "back.out(1.8)" }}, {seg('close', len(L['close']['clips']) - 1) + 0.5:.2f});
  tl.fromTo("#s7chip", {{ y: 30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.5, ease: "power3.out" }}, {seg('close', len(L['close']['clips']) - 1) + 1.0:.2f});

  window.__timelines["main"] = tl;
}})();
</script>
</body>
</html>
"""
    return html_doc


def compose(workdir: Path) -> dict:
    spec = json.loads((workdir / "spec.json").read_text(encoding="utf-8"))
    timings = json.loads((workdir / "timings.json").read_text(encoding="utf-8"))
    _check(spec)
    lay = layout(spec, timings)
    (workdir / "index.html").write_text(build_html(spec, lay), encoding="utf-8")
    hf = workdir / "hyperframes.json"
    if not hf.exists():
        hf.write_text(json.dumps({
            "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
            "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
            "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
            "media": {"autoProxy": True},
        }, indent=2), encoding="utf-8")
    meta = workdir / "meta.json"
    if not meta.exists():
        meta.write_text(json.dumps({"id": workdir.name, "name": workdir.name}), encoding="utf-8")
    return lay


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = compose(Path(sys.argv[1]))
    print(f"index.html written, {out['total']}s")
