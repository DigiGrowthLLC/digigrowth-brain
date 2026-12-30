"""Pre-visit video builder (runs on Dylan's PC, never on Railway: needs Chrome, ffmpeg, node).

  doppler run --project digigrowth --config prd -- python onboarding-agent/previsit-video/build.py <workdir> [--stage all|voice|compose|render]

<workdir> holds spec.json (see spec.example.json) and assets/ (the files spec.assets names).
Stages: voice   -> record each `say` line in the phone agent's voice (Retell 11labs-Kate), trim + level
                   to -16 LUFS, write timings.json
        compose -> compose.py writes index.html from spec + timings
        render  -> lint + validate + inspect, render 1080x1920, then a 720x1280 web copy (preview.mp4)
Output: <workdir>/preview.mp4 (upload size) and <workdir>/full.mp4. Prints one JSON line at the end.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compose as cmp  # noqa: E402
import compose_vsl as vsl  # noqa: E402

HF = "hyperframes@0.10.29"
CHROME = os.environ.get("CHROME_EXE") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SHELL = os.name == "nt"


def run(cmd, cwd=None, check=True, **kw):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       shell=SHELL and cmd[0] in ("npx", "npm"), **kw)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:120]} failed ({r.returncode}): {(r.stderr or r.stdout)[-800:]}")
    return r


def _mod(spec: dict):
    """Pre-visit video (scenes) or funnel VSL (spec.kind == "vsl", generic beats)."""
    return vsl if spec.get("kind") == "vsl" else cmp


def _names(spec: dict) -> list[str]:
    return vsl.scene_names(spec) if spec.get("kind") == "vsl" else cmp.SCENES


def _say(spec: dict, name: str) -> list[str]:
    return vsl.say_lines(spec, name) if spec.get("kind") == "vsl" else spec["scenes"][name]["say"]


def lines_of(spec: dict) -> list[dict]:
    return [{"id": f"{name}_{i}", "text": t.strip()}
            for name in _names(spec) for i, t in enumerate(_say(spec, name))]


def stage_voice(wd: Path, spec: dict) -> None:
    if not os.environ.get("RETELL_API_KEY"):
        raise RuntimeError("RETELL_API_KEY missing: run under `doppler run --project digigrowth --config prd --`")
    if not (HERE / "node_modules").exists():
        run(["npm", "install", "--no-audit", "--no-fund"], cwd=HERE)
    raw, out = wd / "voice_raw", wd / "voice"
    raw.mkdir(exist_ok=True); out.mkdir(exist_ok=True)
    lines = lines_of(spec)
    todo = [l for l in lines if not (out / f"{l['id']}.wav").exists()]  # re-run only what's missing
    if todo:
        (wd / "lines.json").write_text(json.dumps(todo), encoding="utf-8")
        r = run(["node", str(HERE / "record.mjs"), str(wd / "lines.json"), str(raw)],
                check=False, env={**os.environ, "CHROME_EXE": CHROME})
        sys.stdout.write(r.stdout[-1500:])
        if r.returncode != 0:
            raise RuntimeError(f"recording failed: {(r.stderr or r.stdout)[-600:]}")
    timings: dict[str, list[float]] = {n: [] for n in _names(spec)}
    for l in lines:
        dst = out / f"{l['id']}.wav"
        if not dst.exists():
            src = next(raw.glob(f"{l['id']}.*"))
            run(["ffmpeg", "-y", "-i", str(src), "-af",
                 "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
                 "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,"
                 "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "1", str(dst)])
        d = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(dst)]).stdout.strip())
        timings[l["id"].rsplit("_", 1)[0]].append(round(d, 2))
    (wd / "timings.json").write_text(json.dumps(timings), encoding="utf-8")


def stage_compose(wd: Path, spec: dict) -> dict:
    lay = _mod(spec).compose(wd)
    (wd / "package.json").write_text(json.dumps({"name": wd.name, "private": True, "type": "module"}), encoding="utf-8")
    return lay


def stage_render(wd: Path) -> dict:
    for sub in ("lint", "validate"):
        r = run(["npx", "--yes", HF, sub], cwd=wd, check=False)
        if r.returncode != 0:
            raise RuntimeError(f"hyperframes {sub} failed: {(r.stdout + r.stderr)[-800:]}")
    r = run(["npx", "--yes", HF, "inspect"], cwd=wd, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"hyperframes inspect found layout problems (text overflow?): {(r.stdout + r.stderr)[-800:]}")
    full, web = wd / "full.mp4", wd / "preview.mp4"  # VSL: same 1080x1920 render, 720x1280 web copy
    run(["npx", "--yes", HF, "render", "-q", "standard", "-o", str(full), "--quiet"], cwd=wd)
    run(["ffmpeg", "-y", "-i", str(full), "-vf", "scale=720:1280", "-c:v", "libx264", "-crf", "24", "-preset", "slow",
         "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(web)])
    dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(web)]).stdout.strip())
    return {"preview": str(web), "full": str(full), "seconds": round(dur, 1), "bytes": web.stat().st_size}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--stage", default="all", choices=["all", "voice", "compose", "render"])
    a = ap.parse_args()
    wd = Path(a.workdir).resolve()
    spec = json.loads((wd / "spec.json").read_text(encoding="utf-8"))
    _mod(spec)._check(spec)  # fail fast, before any paid/slow step
    beat_files = {bt["photo"] for bt in spec.get("beats", []) if bt.get("photo")}
    for f in set(v for k, v in spec["assets"].items() if not k.endswith("_pos") and v) | {spec["assets"]["logo"]} | beat_files:
        if not (wd / "assets" / f).exists():
            raise RuntimeError(f"asset missing: assets/{f}")
    result: dict = {}
    if a.stage in ("all", "voice"):
        stage_voice(wd, spec)
    if a.stage in ("all", "compose", "render"):
        result["layout_seconds"] = stage_compose(wd, spec)["total"]
    if a.stage in ("all", "render"):
        result.update(stage_render(wd))
    print("RESULT " + json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # one clear line for the worker to report
        print(f"BUILD FAILED: {e}", file=sys.stderr)
        sys.exit(1)
