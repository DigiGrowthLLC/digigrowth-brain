"""Default funnel layout (Pinnacle's, approved 2026-12-30), applied to every
blueprint-derived client funnel.

What it does to a funnel page:
  * swaps each price-anchor `.deal` block for an offer card: orange "Limited
    time offer" bar, the price, the visit name, a short checklist and an
    optional trust line (no struck-through price, no spot counts);
  * phones: hero centered, even spacing, refund line with its icon inline;
  * phones: dark sticky footer with a normal-size button;
  * desktop: hero stays left-aligned, hero button full card width and bigger,
    with a soft pulse.
`limited_time=False` drops the orange bar (use it for clients who don't want
scarcity language, e.g. when the offer can't honestly be limited).
Idempotent: a page that already has the marker is returned unchanged.
"""
from __future__ import annotations

import re
from html import escape

MARKER = "<!--dg-funnel-layout-->"

DEFAULT_BULLETS = (
    "Tell us what is going on and what you have tried",
    "We watch how you move",
    "You decide together what comes next",
)

_DEAL = re.compile(
    r'<div class="deal">\s*<div class="deal-prices">(?P<prices>.*?)</div>\s*'
    r'(?:<div class="deal-spots">.*?</div>\s*)?</div>',
    re.S,
)
_NOW = re.compile(r'<span class="deal-now">(.*?)</span>', re.S)

CSS = """<style>
@keyframes dgpulse{0%,100%{box-shadow:0 6px 22px rgba(255,171,94,.45),0 0 0 0 rgba(255,171,94,.55)}50%{box-shadow:0 6px 26px rgba(255,171,94,.6),0 0 0 9px rgba(255,171,94,0)}}
.deal{padding:24px 22px!important}
.deal-top{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}
.deal-label{font-weight:700;font-size:15px;line-height:1.3}
.deal-list{list-style:none;margin:14px 0 0;padding:14px 0 0;border-top:1px solid rgba(255,255,255,.18);display:grid;gap:9px;font-size:15px;line-height:1.4}
.deal-list li{display:flex;gap:10px;align-items:flex-start}
.deal-list li::before{content:"\\2713";color:#ffab5e;font-weight:800;flex:none}
.deal-trust{margin-top:16px;padding-top:14px;border-top:1px solid rgba(255,255,255,.18);font-size:12.5px;font-weight:600;opacity:.9;line-height:1.5}
.deal-deadline{display:flex;align-items:center;justify-content:center;margin:-24px -22px 18px;padding:11px 14px;background:#ffab5e;color:#0b2e36;border-radius:14px 14px 0 0}
.deal-deadline b{background:#0b2e36;color:#ffab5e;border-radius:999px;padding:3px 10px;font-size:11px;font-weight:800;letter-spacing:.08em;text-transform:uppercase}
.hero .deal + br{display:none}
.hero .deal{margin-bottom:20px}
.hero .deal ~ a.btn{display:flex;justify-content:center;align-items:center;gap:8px;width:100%;max-width:456px;box-sizing:border-box;margin:0 0 18px}
.sticky{flex-direction:column;align-items:stretch;gap:6px;background:#0b3a46!important;border-top:1px solid rgba(255,255,255,.14)!important;padding:9px 14px 12px!important;box-shadow:0 -10px 30px rgba(0,0,0,.28)}
.sticky .tx{display:flex;justify-content:center;align-items:baseline;gap:8px;flex:none;color:#cfe3e8}
.sticky .tx .st-prices{display:inline}
.sticky .tx b.st-now{color:#ffab5e!important;font-size:20px!important}
.sticky .tx .st-spots{display:inline!important;color:#cfe3e8!important;font-weight:600!important;font-size:13px!important;margin:0!important}
.sticky .btn{flex:none!important;width:100%;box-sizing:border-box;padding:13px 14px!important;font-size:15.5px!important;font-weight:800;border-radius:12px;box-shadow:0 4px 14px rgba(255,171,94,.35)!important}
@media(max-width:899px){
 body{padding-bottom:92px!important}
 .hero .w>div:first-child{text-align:center}
 .hero .pill{display:inline-flex}
 .hero h1{margin-bottom:24px!important}
 .hero h1,.hero p{margin-left:auto!important;margin-right:auto!important;text-align:center}
 .hero p{margin-bottom:30px!important;line-height:1.6}
 .hero .dg-vsl-pic{margin:24px auto 28px!important}
 .hero .deal{margin:0 auto 30px!important;max-width:480px;text-align:center}
 .hero .deal-top{justify-content:center;flex-direction:column;gap:4px;align-items:center}
 .hero .deal-list{text-align:left;display:inline-grid;max-width:100%}
 .hero .deal ~ a.btn{margin:0 auto 22px!important}
 .hero .under{display:block!important;text-align:center;line-height:1.5}
 .hero .under svg{display:inline-block!important;vertical-align:-3px;margin-right:6px}
}
@media(min-width:900px){
 .hero .deal ~ a.btn{padding:22px 28px!important;font-size:20px!important;font-weight:800;border-radius:16px;animation:dgpulse 2.2s ease-in-out infinite}
}
</style>"""

_STICKY_TAIL = '<style>.sticky .tx .st-spots::after{content:" \\00b7  Limited time offer"}</style>'


def _card(now: str, label: str, bullets, trust: str, limited_time: bool) -> str:
    bar = '<div class="deal-deadline"><b>Limited time offer</b></div>' if limited_time else ""
    lis = "".join(f"<li>{escape(b)}</li>" for b in bullets)
    tr = f'<div class="deal-trust">{escape(trust)}</div>' if trust else ""
    return (f'<div class="deal">{bar}<div class="deal-top"><span class="deal-now">{now}</span>'
            f'<span class="deal-label">{escape(label)}</span></div><ul class="deal-list">{lis}</ul>{tr}</div>')


def apply(html: str, *, label: str = "New patient visit", bullets=DEFAULT_BULLETS,
          trust: str = "", limited_time: bool = True) -> str:
    """Return `html` with the default funnel layout. Safe to call twice."""
    if not html or MARKER in html:
        return html

    def swap(m: re.Match) -> str:
        n = _NOW.search(m.group("prices"))
        return _card(n.group(1) if n else "$XX", label, bullets, trust, limited_time)

    out = _DEAL.sub(swap, html)
    extra = CSS + (_STICKY_TAIL if limited_time else "") + MARKER
    if "</head>" in out:
        return out.replace("</head>", extra + "</head>", 1)
    return extra + out
