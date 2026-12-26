"""Per-client switches for the text AI, kept in the client's own rules text.

A client's `response_ai_rules` (or context) may carry markers like
`[[visit: consult]]`, the same pattern as the `[[hours: ...]]` marker on blueprint
pages. They are read here and stripped before the model sees the text, so the
global rules in response_ai.py can change per client without a schema change.

  [[visit: consult]]  The paid visit is a consult, not treatment (Pinnacle, Chelsea
                      Murphy, 2026-12-23): the PT talks with the patient, helps
                      decide whether the clinic can help and makes a plan of care.
                      Never "treatment" / "hands-on"; no "normally $150" price
                      anchor or "only N spots" scarcity; the AI asks what is going
                      on, what it stops them doing and what they've tried BEFORE it
                      invites them in. Default (no marker) stays the Boulder wording:
                      a normal full treatment visit.
  [[insurance-eval]]  A returning (past) patient may be booked into an evaluation
                      with no online payment when the AI has confirmed an insurance
                      the clinic accepts (the list lives in the client's context).
                      Any other lead keeps the normal paid-visit flow.
"""
import re

_MARKER = re.compile(r"\[\[\s*([a-z][a-z-]*)\s*(?::\s*([^\]]*?))?\s*\]\]", re.I)


def parse(*texts: str | None) -> dict[str, str]:
    """{flag: value} for every marker found in the given texts ('' if no value)."""
    out: dict[str, str] = {}
    for text in texts:
        for m in _MARKER.finditer(text or ""):
            out[m.group(1).lower()] = (m.group(2) or "").strip().lower()
    return out


def strip(text: str | None) -> str:
    """The text with markers removed, so the model never sees them."""
    return re.sub(r"\n{3,}", "\n\n", _MARKER.sub("", text or "")).strip()


def is_consult(flags: dict[str, str]) -> bool:
    return flags.get("visit") == "consult"


def insurance_eval(flags: dict[str, str]) -> bool:
    return "insurance-eval" in flags
