"""Funnel VSL: spec.json (kind "vsl") + timings.json -> a Hyperframes project (index.html).

Same look as the pre-visit video (clinic colors, offset photo cards, ghost numbers) but a sales arc
made of generic beats, each timed to its own narration clips:

  photo   headline + one real photo + optional chip
  steps   headline + three cards (label, title, plain line)
  review  one real review as a card (verbatim, first name only)
  statement  big headline + optional chip, no photo (generic/sample VSLs)
  cta     clinic, address, big booking button

spec = {"kind": "vsl", "brand": {...as previsit}, "assets": {"logo": "logo.png", ...},
        "who": {"name": "..."}, "address": {"street": "...", "line2": "...", "bar": "..."},
        "beats": [{"id": "hook", "type": "review", "say": ["..."], "quote": "...", "name": "Barry"}, ...]}
Never in a VSL: price, spots/urgency, guarantee, visit length, outcome promises (see the funnel-vsl skill).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from compose import _br, _e, SpecError  # same escaping + error type as the pre-visit composer

LEAD, SEG_GAP, BEAT_GAP, TAIL, OVERLAP = 0.3, 0.35, 0.25, 1.6, 0.3
TYPES = ("photo", "steps", "review", "cta", "statement")
LIMITS = {"title": 44, "chip": 40, "step.title": 24, "step.plain": 56, "step.label": 14, "quote": 170,
          "name": 20, "button": 22, "tag": 34}


def scene_names(spec: dict) -> list[str]:
    return [b["id"] for b in spec["beats"]]


def say_lines(spec: dict, name: str) -> list[str]:
    return next(b for b in spec["beats"] if b["id"] == name)["say"]


def _check(spec: dict) -> None:
    def need(c, m):
        if not c:
            raise SpecError(m)

    def lim(key, val, where):
        n = len((val or "").replace("<br>", " "))
        need(n <= LIMITS[key], f"{where}: {key} is {n} characters, the card fits {LIMITS[key]}: '{val}'")

    beats = spec.get("beats") or []
    need(4 <= len(beats) <= 10, "a VSL needs 4 to 10 beats")
    need(beats[-1].get("type") == "cta", "the last beat must be type cta")
    ids = [b.get("id") for b in beats]
    need(len(set(ids)) == len(ids) and all(ids), "every beat needs a unique id")
    words = 0
    for b in beats:
        w = f"beat {b.get('id')}"
        need(b.get("type") in TYPES, f"{w}: type must be one of {TYPES}")
        need(isinstance(b.get("say"), list) and b["say"] and all(isinstance(x, str) and x.strip() for x in b["say"]),
             f"{w}: say must be a non-empty list")
        words += sum(len(x.split()) for x in b["say"])
        if b.get("title"):
            lim("title", b["title"], w)
        if b.get("tag"):
            lim("tag", b["tag"], w)
        if b.get("chip"):
            lim("chip", b["chip"], w)
        if b["type"] == "photo":
            need(b.get("photo"), f"{w}: photo missing")
        if b["type"] == "statement":
            need(b.get("title"), f"{w}: title missing")
        if b["type"] == "steps":
            need(len(b.get("steps") or []) == 3, f"{w}: steps needs exactly 3")
            for s in b["steps"]:
                lim("step.label", s.get("label"), w); lim("step.title", s.get("title"), w); lim("step.plain", s.get("plain"), w)
        if b["type"] == "review":
            lim("quote", b.get("quote"), w); lim("name", b.get("name"), w)
            need(" " not in (b.get("name") or "x").strip(), f"{w}: review name must be a first name only")
        if b["type"] == "cta":
            lim("button", b.get("button"), w)
    need(words <= 230, f"narration is {words} words; a 60-90s VSL stays under 230")
    need(spec.get("address", {}).get("street"), "address.street missing")


def layout(spec: dict, timings: dict) -> dict:
    t, beats = LEAD, {}
    for i, b in enumerate(spec["beats"]):
        durs = timings[b["id"]]
        if len(durs) != len(b["say"]):
            raise SpecError(f"timings.{b['id']} has {len(durs)} clips, spec has {len(b['say'])} lines")
        starts = []
        for d in durs:
            starts.append(round(t, 2)); t += d + SEG_GAP
        end = starts[-1] + durs[-1]
        last = i == len(spec["beats"]) - 1
        beats[b["id"]] = {"clips": [{"start": s, "dur": d} for s, d in zip(starts, durs)],
                          "t0": max(0.0, round(starts[0] - LEAD, 2)),
                          "t1": round(end + (TAIL if last else BEAT_GAP + OVERLAP), 2)}
        t = end + BEAT_GAP
    return {"beats": beats, "total": beats[spec["beats"][-1]["id"]]["t1"]}


def build_html(spec: dict, lay: dict) -> str:
    b, a, addr = spec["brand"], spec["assets"], spec["address"]
    beats, L, total, n = spec["beats"], lay["beats"], lay["total"], len(spec["beats"])

    def seg(bid, i):
        c = L[bid]["clips"]
        return c[i]["start"] if i < len(c) else round(c[-1]["start"] + 0.9 * (i - len(c) + 1), 2)

    sections, tl_js, audio, k = [], [], "", 0
    for idx, bt in enumerate(beats, 1):
        bid, typ, p = bt["id"], bt["type"], f"#b{idx}"
        t0, t1 = L[bid]["t0"], L[bid]["t1"]
        dur = round(t1 - t0, 2)
        for i, c in enumerate(L[bid]["clips"]):
            audio += (f'<audio id="v{k}" src="voice/{bid}_{i}.wav" data-start="{c["start"]}" data-duration="{c["dur"]}" '
                      f'data-track-index="{20 + k}" data-volume="1"></audio>\n  ')
            k += 1
        head = (f'<div data-layout-allow-occlusion data-layout-allow-overflow class="ghost" id="b{idx}ghost">{idx:02d}</div>'
                f'<div class="tag mono" id="b{idx}tag" style="left:0;top:0">{_e(bt.get("tag") or "")}</div>'
                f'<div class="rule" id="b{idx}rule" style="left:0;top:48px;width:300px"></div>')
        body, anim = "", [
            f'fade("{p}", {t0}, {dur});',
            f'intro("{p}", {t0 + 0.2:.2f});']
        if typ == "photo":
            body = (f'<h2 class="h-lg" id="b{idx}h" style="position:absolute;left:0;top:90px;width:920px">{_br(bt.get("title") or "")}</h2>'
                    f'<div class="offset" id="b{idx}off" style="left:30px;top:540px;width:920px;height:980px"></div>'
                    f'<div class="photo" id="b{idx}photo" style="left:0;top:510px;width:920px;height:980px">'
                    f'<img data-layout-allow-overflow id="b{idx}img" src="assets/{_e(bt["photo"])}" style="object-position:{_e(bt.get("pos") or "50% 30%")};transform-origin:{_e(bt.get("pos") or "50% 30%")}" /></div>'
                    + (f'<div class="chip" id="b{idx}chip" style="left:36px;top:1400px;font-size:28px">{_e(bt["chip"])}</div>' if bt.get("chip") else ""))
            anim += [f'tl.fromTo("{p}h",{{y:60,opacity:0}},{{y:0,opacity:1,duration:0.9,ease:"power4.out"}},{t0 + 0.5:.2f});',
                     f'photoIn("{p}",{t0 + 1.0:.2f});',
                     f'tl.fromTo("{p}img",{{scale:1.0}},{{scale:1.14,duration:{round(dur - 1.0, 2)},ease:"none"}},{t0 + 1.0:.2f});']
            if bt.get("chip"):
                anim.append(f'tl.fromTo("{p}chip",{{x:-60,opacity:0}},{{x:0,opacity:1,duration:0.6,ease:"back.out(1.6)"}},{seg(bid, min(1, len(L[bid]["clips"]) - 1)) + 0.3:.2f});')
        elif typ == "statement":
            body = (f'<h2 id="b{idx}h" style="position:absolute;left:0;top:300px;width:920px;font-size:120px;line-height:1.0">{_br(bt["title"])}</h2>'
                    + (f'<div class="chip" id="b{idx}chip" style="left:0;top:1100px;font-size:30px">{_e(bt["chip"])}</div>' if bt.get("chip") else ""))
            anim.append(f'tl.fromTo("{p}h",{{y:70,opacity:0}},{{y:0,opacity:1,duration:0.9,ease:"power4.out"}},{t0 + 0.5:.2f});')
            if bt.get("chip"):
                anim.append(f'tl.fromTo("{p}chip",{{y:40,opacity:0}},{{y:0,opacity:1,duration:0.5,ease:"back.out(1.6)"}},{seg(bid, 0) + 0.8:.2f});')
        elif typ == "steps":
            cards = ""
            for j, s in enumerate(bt["steps"]):
                cards += (f'<div class="card" id="b{idx}s{j}" style="left:0;top:{470 + j * 360}px;width:920px;height:310px;padding:40px 52px">'
                          f'<div class="num mono">{_e(s["label"])}</div><h2 style="font-size:70px;margin-top:10px">{_e(s["title"])}</h2>'
                          f'<div style="font-size:36px;color:var(--muted);margin-top:14px;line-height:1.2">{_e(s["plain"])}</div></div>')
            body = f'<h2 class="h-lg" id="b{idx}h" style="position:absolute;left:0;top:90px;width:920px">{_br(bt.get("title") or "")}</h2>' + cards
            anim.append(f'tl.fromTo("{p}h",{{x:-70,opacity:0}},{{x:0,opacity:1,duration:0.8,ease:"power3.out"}},{t0 + 0.5:.2f});')
            for j in range(3):
                anim.append(f'tl.fromTo("{p}s{j}",{{x:120,opacity:0}},{{x:0,opacity:1,duration:0.8,ease:"expo.out"}},{seg(bid, min(j + 1, len(L[bid]["clips"]) - 1)) if len(L[bid]["clips"]) > 1 else t0 + 1.0 + j * 1.6:.2f});')
        elif typ == "review":
            q = bt["quote"]
            size = 76 if len(q) <= 70 else 66 if len(q) <= 110 else 58 if len(q) <= 140 else 52
            body = (f'<div class="card" id="b{idx}card" style="left:0;top:330px;width:920px;padding:64px 56px">'
                    f'<div class="stars" id="b{idx}stars"></div>'
                    f'<div class="quote" style="font-size:{size}px;margin-top:34px">&ldquo;{_e(q)}&rdquo;</div>'
                    f'<div class="who mono" style="margin-top:30px">{_e(bt["name"])} &middot; Patient review</div></div>'
                    + (f'<div class="chip" id="b{idx}chip" style="left:0;top:1260px;font-size:28px">{_e(bt["chip"])}</div>' if bt.get("chip") else ""))
            anim += [f'tl.fromTo("{p}card",{{y:90,opacity:0}},{{y:0,opacity:1,duration:0.8,ease:"expo.out"}},{t0 + 0.6:.2f});',
                     f'tl.fromTo("{p}stars svg",{{scale:0,rotation:-40}},{{scale:1,rotation:0,duration:0.35,ease:"back.out(2.4)",stagger:0.07}},{t0 + 1.1:.2f});']
            if bt.get("chip"):
                anim.append(f'tl.fromTo("{p}chip",{{y:40,opacity:0}},{{y:0,opacity:1,duration:0.5,ease:"back.out(1.6)"}},{t0 + 2.0:.2f});')
        else:  # cta
            body = (f'<h2 class="h-lg" id="b{idx}h" style="position:absolute;left:0;top:90px;width:920px">{_br(bt.get("title") or "")}</h2>'
                    f'<div id="b{idx}addr" style="position:absolute;left:0;top:560px;width:920px"><div style="font-size:58px;font-weight:900;line-height:1.05">{_e(addr["street"])}</div>'
                    f'<div style="font-size:48px;font-weight:700;margin-top:10px;line-height:1.15">{_br(addr.get("line2") or "")}</div></div>'
                    f'<div id="b{idx}btn" style="position:absolute;left:0;top:1000px;width:920px;padding:56px 0;border-radius:999px;background:var(--accent);color:#fff;text-align:center;font-size:62px;font-weight:900;box-shadow:12px 12px 0 var(--ink)">{_e(bt["button"])}</div>'
                    f'<img id="b{idx}mark" src="assets/{_e(a.get("logo_close") or a["logo"])}" style="position:absolute;left:0;top:1340px;width:520px;height:100px;object-fit:contain;object-position:left center" />'
                    + (f'<div class="chip" id="b{idx}chip" style="left:0;top:1470px;font-size:28px">{_e(bt["chip"])}</div>' if bt.get("chip") else ""))
            last = len(L[bid]["clips"]) - 1
            anim += [f'tl.fromTo("{p}h",{{y:60,opacity:0}},{{y:0,opacity:1,duration:0.9,ease:"power4.out"}},{t0 + 0.5:.2f});',
                     f'tl.fromTo("{p}addr",{{x:-60,opacity:0}},{{x:0,opacity:1,duration:0.7,ease:"power3.out"}},{t0 + 1.4:.2f});',
                     f'tl.fromTo("{p}btn",{{y:50,opacity:0,scale:0.94}},{{y:0,opacity:1,scale:1,duration:0.7,ease:"back.out(1.7)"}},{seg(bid, last):.2f});',
                     f'tl.to("{p}btn",{{scale:1.05,duration:0.3,ease:"power2.out",yoyo:true,repeat:3}},{seg(bid, last) + 0.9:.2f});',
                     f'tl.fromTo("{p}mark",{{opacity:0,y:20}},{{opacity:1,y:0,duration:0.6}},{seg(bid, last) + 0.6:.2f});']
            if bt.get("chip"):
                anim.append(f'tl.fromTo("{p}chip",{{y:30,opacity:0}},{{y:0,opacity:1,duration:0.5,ease:"power3.out"}},{seg(bid, last) + 1.0:.2f});')
        sections.append(f'<section id="b{idx}" class="scene clip" data-start="{t0}" data-duration="{dur}" data-track-index="{idx}">'
                        f'<div class="zone">{head}{body}</div></section>')
        tl_js.append("  " + "\n  ".join(anim))
        tl_js.append(f'  pages.push([{round(t0 + 0.1, 2)}, "{idx:02d}"]);')

    return f"""<!doctype html>
<html lang="en" data-resolution="portrait">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1080, height=1920" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
  :root {{ --bg: {b['bg']}; --panel: {b['panel']}; --ink: {b['ink']}; --muted: {b['muted']}; --accent: {b['accent']}; --accent-soft: {b['accent_soft']}; --line: {b['line']}; }}
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: var(--bg); }}
  body {{ font-family: 'Montserrat', sans-serif; color: var(--ink); }}
  #root {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; }}
  .mono {{ font-family: 'IBM Plex Mono', monospace; letter-spacing: 0.08em; text-transform: uppercase; }}
  #bgfill {{ position: absolute; inset: 0; background: var(--bg); }}
  #glowA {{ position: absolute; left: -260px; top: 1180px; width: 900px; height: 900px; border-radius: 50%; background: radial-gradient(circle, color-mix(in srgb, var(--accent-soft) 55%, transparent) 0%, transparent 68%); }}
  #glowB {{ position: absolute; right: -300px; top: 120px; width: 900px; height: 900px; border-radius: 50%; background: radial-gradient(circle, color-mix(in srgb, var(--accent) 20%, transparent) 0%, transparent 68%); }}
  #topbar {{ position: absolute; left: 80px; right: 80px; top: 74px; height: 76px; display: flex; justify-content: space-between; align-items: center; }}
  #logo {{ height: 76px; width: auto; max-width: 560px; object-fit: contain; object-position: left center; mix-blend-mode: multiply; }}
  #pager {{ font-size: 20px; font-weight: 700; color: var(--muted); text-align: right; line-height: 1.5; }}
  #pager b {{ color: var(--ink); font-size: 28px; }}
  #botbar {{ position: absolute; left: 80px; right: 80px; top: 1806px; height: 44px; border-top: 3px solid var(--ink); padding-top: 14px; font-size: 20px; color: var(--muted); display: flex; justify-content: space-between; }}
  .scene {{ position: absolute; inset: 0; opacity: 0; }}
  .zone {{ position: absolute; left: 80px; right: 80px; top: 230px; height: 1520px; }}
  h2 {{ font-weight: 900; line-height: 0.98; letter-spacing: -0.02em; }}
  .h-lg {{ font-size: 96px; }}
  .ghost {{ position: absolute; right: -10px; top: -90px; font-size: 520px; font-weight: 900; color: var(--accent); opacity: 0.12; line-height: 1; letter-spacing: -0.06em; }}
  .photo {{ position: absolute; overflow: hidden; border-radius: 28px; border: 4px solid var(--ink); background: #ccc; }}
  .photo img {{ position: absolute; width: 100%; height: 100%; object-fit: cover; }}
  .offset {{ position: absolute; border-radius: 28px; background: var(--accent); }}
  .chip {{ position: absolute; display: inline-block; padding: 14px 24px; border-radius: 999px; background: var(--ink); color: var(--panel); font-size: 24px; font-weight: 700; white-space: nowrap; }}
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
  <div id="bgfill"></div><div id="glowA"></div><div id="glowB"></div>
  <div id="topbar"><img id="logo" src="assets/{_e(a['logo'])}" alt="{_e(b['name'])}" /><div id="pager" class="mono"><b id="pgNum">01</b> / {n:02d}</div></div>
  <div id="botbar" class="mono"><span>{_e(b['name'])}</span><span>{_e(addr.get('bar') or addr['street'])}</span></div>
  {chr(10).join(sections)}
  {audio}
</div>
<script>
window.__timelines = window.__timelines || {{}};
(function () {{
  const tl = gsap.timeline({{ paused: true }});
  const NS = "http://www.w3.org/2000/svg";
  const pages = [];
  tl.fromTo("#glowA", {{ scale: 1 }}, {{ scale: 1.18, duration: {total} / 2, ease: "sine.inOut" }}, 0);
  tl.to("#glowA", {{ scale: 1, duration: {total} / 2, ease: "sine.inOut" }}, {total} / 2);
  tl.fromTo("#topbar", {{ opacity: 0, y: -20 }}, {{ opacity: 1, y: 0, duration: 0.6, ease: "power3.out" }}, 0.1);
  tl.fromTo("#botbar", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.6 }}, 0.4);
  document.querySelectorAll('[id$="stars"]').forEach((el) => {{
    for (let i = 0; i < 5; i++) {{
      const s = document.createElementNS(NS, "svg");
      s.setAttribute("width", "48"); s.setAttribute("height", "48"); s.setAttribute("viewBox", "0 0 24 24");
      s.innerHTML = '<path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3 6.1 20.6l1.3-6.6L2.5 9.4l6.6-.8z" fill="{b['accent']}" stroke="{b['ink']}" stroke-width="1.4" stroke-linejoin="round"/>';
      el.appendChild(s);
    }}
  }});
  const fade = (id, t0, dur, out = 0.4) => {{
    tl.fromTo(id, {{ opacity: 0 }}, {{ opacity: 1, duration: 0.4 }}, t0);
    tl.to(id, {{ opacity: 0, duration: out }}, t0 + dur - out);
  }};
  const intro = (p, t) => {{
    tl.fromTo(p + "ghost", {{ x: 80, opacity: 0 }}, {{ x: 0, opacity: 0.12, duration: 1.1, ease: "power3.out" }}, t);
    tl.fromTo(p + "tag", {{ x: -30, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.5, ease: "power3.out" }}, t + 0.1);
    tl.fromTo(p + "rule", {{ scaleX: 0 }}, {{ scaleX: 1, duration: 0.7, ease: "expo.out" }}, t + 0.15);
  }};
  const photoIn = (p, t) => {{
    tl.fromTo(p + "off", {{ x: -40, y: -40, opacity: 0 }}, {{ x: 0, y: 0, opacity: 1, duration: 0.7, ease: "power3.out" }}, t);
    tl.fromTo(p + "photo", {{ y: 70, opacity: 0, scale: 0.96 }}, {{ y: 0, opacity: 1, scale: 1, duration: 0.8, ease: "expo.out" }}, t + 0.1);
  }};
{chr(10).join(tl_js)}
  pages.forEach(([t, v]) => tl.call(() => {{ document.getElementById("pgNum").textContent = v; }}, null, t));
  window.__timelines["main"] = tl;
}})();
</script>
</body>
</html>
"""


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
            "media": {"autoProxy": True}}, indent=2), encoding="utf-8")
    meta = workdir / "meta.json"
    if not meta.exists():
        meta.write_text(json.dumps({"id": workdir.name, "name": workdir.name}), encoding="utf-8")
    return {"total": lay["total"]}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(f"index.html written, {compose(Path(sys.argv[1]))['total']}s")
