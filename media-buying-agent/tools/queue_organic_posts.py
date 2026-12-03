"""Queue approved creatives as organic posts the OS publishes itself
(dashboard/backend/organic_posts.py, 2026-12-03).

posts.json: [{"file": "clients/<slug>/creatives/c1-.../final.mp4", "caption": "...", "label": "c1 back pain",
              "at": "2026-12-10T10:30" (optional)}]
Paths are relative to media-buying-agent/ (or absolute). Each file is uploaded
to R2, then queued: one every 3 days from --start (default: tomorrow, or after
the last queued post), 10:30 clinic time, Facebook + Instagram.

  doppler run --project digigrowth --config prd -- python media-buying-agent/tools/queue_organic_posts.py <client id> posts.json [--start 2026-12-10] [--dry-run]

Captions: the ad's hook + story without ad-only urgency, soft CTA, 3-5 local
hashtags. Images JPG/PNG at 4:5 or 1:1, videos 9:16 (posted as Reels).
"""
import argparse
import base64
import json
import mimetypes
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "dashboard" / "backend"))


def api(method: str, path: str, body=None):
    req = urllib.request.Request(os.environ["DASHBOARD_URL"].rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{os.environ['DASHBOARD_PASSWORD']}".encode()).decode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read() or "null")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("client_id", type=int)
    ap.add_argument("posts_json")
    ap.add_argument("--start", help="YYYY-MM-DD of the first post")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    posts = json.loads(Path(args.posts_json).read_text(encoding="utf-8"))
    import r2_storage
    out = []
    for p in posts:
        path = Path(p["file"])
        path = path if path.is_absolute() else ROOT / path
        if not path.is_file():
            sys.exit(f"Missing file: {path}")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if not (ctype.startswith("image/") or ctype.startswith("video/")):
            sys.exit(f"Not an image or video: {path}")
        if not (p.get("caption") or "").strip():
            sys.exit(f"No caption for {path.name}")
        key = r2_storage.make_key(args.client_id, f"organic-{path.name}")
        if args.dry_run:
            print(f"would upload {path} -> {key}")
        else:
            r2_storage.upload_file(str(path), key, ctype)
        out.append({"r2_key": key, "media_type": "video" if ctype.startswith("video/") else "image",
                    "caption": p["caption"].strip(), "label": p.get("label") or path.parent.name, "at": p.get("at")})
    if args.dry_run:
        print(json.dumps(out, indent=1))
        return
    res = api("POST", f"/api/clients/{args.client_id}/organic-posts", {"posts": out, "start": args.start})
    for p in res["posts"]:
        print(f"{p['scheduled_at'][:16]}  {p['media_type']:5}  {p.get('label')}")
    print(f"Queued {len(res['posts'])} posts.")


if __name__ == "__main__":
    main()
