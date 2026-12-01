"""Stops an ad build when its on-screen text or spoken words state how long a visit is.

Dylan's rule (2026-11-16, re-confirmed 2026-12-01 after Boulder's C2 shipped "A full hour, one on one"):
marketing never states the visit length ("a $49 assessment", never "a 60-minute $49 assessment",
"a full hour", "30 min"). A patient can still be told if they ask, by a person or the AI agents.

Every ad builder runs this before rendering:
- assemble_ugc_ad.py: the spec's text (hook, label, proof, end card) and the transcribed captions
- assemble_pov_ad.py: the spec's text (beat cards, proof, end card)
library_ad.py builds through those two, so it's covered too.

A phrase that names a duration but isn't about the visit (e.g. a POV beat about a competitor's
"15-minute PT visit") can be let through per ad with  "allow_length_phrases": ["15-minute PT visit"]
in the spec, only when Dylan has OK'd that ad.
"""
import re

_NUM = r"(?:\d{1,3}|fifteen|twenty|thirty|forty[- ]five|forty|fifty|sixty|ninety)"
# A free phone call / consult offer may name its length: there the length is the pitch (Dylan, 2026-11-16).
_CALL = r"""(?![\s"'-]*(?:free\s+)?(?:phone\s+|video\s+)?(?:"[^"]{0,60}"\s+)?(?:call|consult|consultation|phone)\b)"""
_VISIT = r"(?:session|visit|appointment|assessment|evaluation|exam|one[- ]on[- ]one|with\s+(?:dr|me|him|her|the))"
PATTERNS = [
    re.compile(rf"\b{_NUM}\s*(?:-|\s)?\s*(?:mins?|minutes?|hrs?|hours?)\b{_CALL}", re.I),
    re.compile(r"\b(?:full|whole|entire)\s+hour\b", re.I),
    re.compile(rf"\b(?:an?|one)\s+hour(?:[- ]long)?[\s,]+{_VISIT}", re.I),
    re.compile(r"\bhour[- ]long\b", re.I),
    re.compile(r"\bhalf[- ]an?[- ]hour\b", re.I),
]
_SKIP_KEYS = {"path", "clip", "take", "music", "logo", "slug", "palette", "caption_fixes", "allow_length_phrases"}


def spec_strings(obj, key=None):
    """Every human-readable string in a spec (file paths, slugs and colors skipped)."""
    if key in _SKIP_KEYS:
        return
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from spec_strings(v, k)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from spec_strings(v, key)


def find_lengths(texts, allow=()):
    allow = [a.lower() for a in allow or ()]
    hits = []
    for t in texts:
        if not t:
            continue
        low = t.lower()
        for pat in PATTERNS:
            for m in pat.finditer(t):
                if any(m.group(0).lower() in a and a in low for a in allow):
                    continue
                hits.append(f'"{m.group(0)}" in: {t.strip()[:120]}')
    return hits


def check(texts, allow=(), where="ad"):
    hits = find_lengths(texts, allow)
    if hits:
        raise SystemExit(
            f"Visit length stated in the {where} (never allowed in marketing, Dylan 2026-11-16):\n  "
            + "\n  ".join(hits)
            + "\nReword it (e.g. 'one on one with Dr. X', not 'a full hour'), re-cut the take, or, only if Dylan "
              "OK'd this exact phrase and it isn't about the visit, list it under \"allow_length_phrases\" in the spec."
        )
