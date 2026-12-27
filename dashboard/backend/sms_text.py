"""
GSM-7 safety net for outbound SMS bodies.

Twilio bills SMS per segment, and segment size depends entirely on encoding:
GSM-7 gets 160 chars/segment (153 when concatenated across multiple
segments); the moment a body contains even one character outside the GSM-7
character set, Twilio silently re-encodes the *entire* message as UCS-2,
cutting the limit to 70 chars/segment (67 concatenated) — often 2x+ the
segment count, and therefore 2x+ the cost, for the same visible text.

The usual offenders are typographic characters a writer reaches for
automatically and never notices: em/en dashes, curly quotes, ellipses, and
emoji. gsm7_safe() normalizes those to their GSM-7-safe equivalents before a
body ever reaches Twilio, so a stray em dash in a template can't silently
double the bill.
"""

_REPLACEMENTS = {
    "—": "-",   # em dash —
    "–": "-",   # en dash –
    "‘": "'",   # left single quote '
    "’": "'",   # right single quote '
    "“": '"',   # left double quote "
    "”": '"',   # right double quote "
    "…": "...", # ellipsis …
    "\U0001f44d": "a thumbs up",  # 👍
}


def gsm7_safe(text: str) -> str:
    if not text:
        return text
    for bad, good in _REPLACEMENTS.items():
        text = text.replace(bad, good)
    return text


# The AI agents never add an opt-out line (Dylan, 2026-12-05 for reactivation,
# extended to every AI-written text 2026-12-27): Meta leads agreed to texts on the
# form (its consent text carries the STOP wording) and database leads already know
# the clinic. A STOP reply is still honored (lead_flags + Twilio 21610).
import re as _re

_OPT_OUT = _re.compile(
    r"[ \t]*(?:\(?\s*)?\b(?:reply|text|send)\s+(?:\"|')?stop(?:\"|')?\s+(?:to|2)\s+(?:opt[\s-]?out|unsubscribe|stop|end|cancel)"
    r"(?:\s+(?:of\s+)?(?:these\s+|future\s+)?(?:texts|messages|sms))?\s*\)?[.!]?",
    _re.I,
)


def strip_opt_out(text: str) -> str:
    """Removes a 'Reply STOP to opt out.' style line from an AI-written text."""
    if not text:
        return text
    out = _OPT_OUT.sub("", text)
    out = _re.sub(r"[ \t]+\n", "\n", out)
    out = _re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()
