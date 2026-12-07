"""Shows a client's funnel on their own go.<domain> once that domain is proven
live (Marketing Setup 'dns' step ticked by guide_autocheck), else as stored."""
import re

import setup_steps


async def own_funnel_domain(conn, client_id: int) -> str | None:
    cfg = await conn.fetchrow(
        "SELECT funnel_domain, guide_progress FROM client_marketing_config WHERE client_id = $1", client_id)
    if not cfg or not cfg["funnel_domain"]:
        return None
    if not (setup_steps._decode(cfg["guide_progress"], {}).get("v2") or {}).get("dns"):
        return None
    return re.sub(r"^https?://", "", cfg["funnel_domain"].strip()).strip("/") or None


def on_own_domain(url: str | None, domain: str | None) -> str | None:
    """A stored /lp/<slug> funnel URL (Railway or pages host) -> https://<domain>."""
    if url and domain and re.match(r"^https?://[^/]+/lp/[A-Za-z0-9_-]+/?$", url.strip()):
        return f"https://{domain}"
    return url
