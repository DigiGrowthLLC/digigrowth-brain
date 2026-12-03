"""Evolve PT blueprint: 3 "your own content" ads rebuilt from Dr. Morgan's professional photoshoot (2026-12-01).
Replaces build_own.py's reel cuts (music-only reels of an empty gym / exercise demos looked weak, Dylan 2026-12-01).
Each ad: 5 of her real website photos with a slow push-in + crossfades, hook card 0-3s, name lower-third,
a real 5-star Google review card, then the 4s offer end card. Music bed = her own reel's audio.
Expects site_photos_full/ (full-res Wix originals: static.wixstatic.com/media/<id>) and vids/<reel>.mp4.
Usage: python scripts/build_photo.py [name ...]   (run from the blueprint folder)"""
import pathlib, subprocess, sys
from PIL import Image
P = pathlib.Path(__file__).resolve().parent.parent
REPO = pathlib.Path(r"C:/Users/dylan/Videos/Business/AI Agents/DigiGrowth-Brain")
sys.path.insert(0, str(REPO / "media-buying-agent/tools"))
import ad_overlays as ov  # noqa: E402

CARD, ACC, WARM = (24, 34, 30), (117, 168, 149), (214, 236, 226)
ov.set_palette(card=CARD, accent=ACC, panel=(32, 46, 40))
W, H, FPS, END_S, XF = 1080, 1920, 30, 4.0, 0.35
SHOT, SXF = 3.6, 0.5          # seconds per photo, photo crossfade
SRC, V, OUT, WORK = P / "site_photos_full", P / "vids", P / "ads", P / "photo_work"
OUT.mkdir(exist_ok=True); WORK.mkdir(exist_ok=True)
NAME = ("Dr. Morgan Gese, DPT, OCS", "Evolve Physical Therapy · Richland")

# photo id prefix -> (focus x, focus y) as fractions, for the 9:16 crop
PH = {
    "6959b0": (0.5, 0.42),   # headshot in the clinic
    "005e94": (0.5, 0.5),    # sitting with a patient, talking it through
    "9a90d3": (0.42, 0.55),  # hands-on neck work
    "8bcaef": (0.55, 0.5),   # coaching a deadlift
    "fe78f8": (0.5, 0.5),    # hands-on low back
    "554351": (0.55, 0.5),   # coaching a squat
    "587e74": (0.4, 0.5),    # banded hip work (landscape)
    "dc6db7": (0.62, 0.5),   # neck release (landscape)
    "865e26": (0.5, 0.5),    # cupping
    "7e1f74": (0.5, 0.5),    # dry needling
}
AD = {
    "own-meet": dict(
        music="DP2PZuaESPi", hook="A full hour, one-on-one, with a Doctor of PT. Every visit.",
        photos=["6959b0", "005e94", "9a90d3", "8bcaef", "fe78f8"],
        quote="After working with several physical therapists, she stands out by a mile.", who="Jennifer, Google review"),
    "own-lifter": dict(
        music="DP2PZuaESPi", hook="Hurts every time you lift? Rest isn't a plan.",
        photos=["554351", "8bcaef", "587e74", "fe78f8", "6959b0"],
        quote="After just one consult and a session my knee mobility improved.", who="Dylan, Google review"),
    "own-handson": dict(
        music="DO68xpUjuo5", hook="Pain keeps coming back? The sore spot isn't the whole story.",
        photos=["dc6db7", "865e26", "7e1f74", "9a90d3", "6959b0"],
        quote="She took the time to figure out what was going on.", who="Casey, Google review"),
}


def run(cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def photo(pid):
    return next(SRC.glob(f"bc5a75_{pid}*"))


def crop916(pid, out):
    """Largest 9:16 box around the focus point, at 2x output size so the push-in stays sharp."""
    im = Image.open(photo(pid)).convert("RGB")
    fx, fy = PH[pid]
    w, h = im.size
    cw, ch = (w, int(w * 16 / 9)) if w * 16 / 9 <= h else (int(h * 9 / 16), h)
    x = min(max(int(fx * w - cw / 2), 0), w - cw)
    y = min(max(int(fy * h - ch / 2), 0), h - ch)
    im.crop((x, y, x + cw, y + ch)).resize((W * 2, H * 2), Image.LANCZOS).save(out, quality=92)


def white_logo():
    out = WORK / "logo_white.png"
    lg = Image.open(P / "logo.png").convert("RGBA")
    Image.merge("RGBA", (*[Image.new("L", lg.size, 255)] * 3, lg.getchannel("A"))).save(out)
    return out


def build(name, ad):
    work = WORK / name; work.mkdir(exist_ok=True)
    n = len(ad["photos"])
    frames = int(SHOT * FPS)
    inputs, parts = [], []
    for i, pid in enumerate(ad["photos"]):
        jp = work / f"p{i}.jpg"
        crop916(pid, jp)
        inputs += ["-loop", "1", "-t", f"{SHOT}", "-i", jp]
        # alternate push-in / pull-out, 1.00 <-> 1.08
        z = f"1+0.08*on/{frames}" if i % 2 == 0 else f"1.08-0.08*on/{frames}"
        parts.append(f"[{i}:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
                     f"setsar=1,format=yuv420p,trim=duration={SHOT},setpts=PTS-STARTPTS[s{i}]")
    chain, last = [], "s0"
    for i in range(1, n):
        off = i * (SHOT - SXF)
        chain.append(f"[{last}][s{i}]xfade=transition=fade:duration={SXF}:offset={off:.3f}[x{i}]")
        last = f"x{i}"
    dur = n * SHOT - (n - 1) * SXF
    ov.hook_card(W, H, ad["hook"], int(H * 0.79), size=62).save(work / "hook.png")
    ov.lower_third(W, H, NAME[0], NAME[1], int(H * 0.74)).save(work / "name.png")
    ov.proof_card(W, H, ad["quote"], ad["who"], int(H * 0.76)).save(work / "proof.png")
    ih = n
    inputs += ["-i", work / "hook.png", "-i", work / "name.png", "-i", work / "proof.png",
               "-stream_loop", "-1", "-i", V / f"{ad['music']}.mp4"]
    p0, p1 = 2 * (SHOT - SXF) + 0.6, 3 * (SHOT - SXF) + SHOT - 0.4  # proof over photos 3-4
    fc = ";".join(parts) + ";" + ";".join(chain) + ";" + \
        f"[{last}][{ih}:v]overlay=0:0:enable='lt(t,3.0)'[vh];" \
        f"[vh][{ih + 1}:v]overlay=0:0:enable='between(t,3.2,{p0 - 0.2:.2f})'[vn];" \
        f"[vn][{ih + 2}:v]overlay=0:0:enable='between(t,{p0:.2f},{p1:.2f})'[vout];" \
        f"[{ih + 3}:a]atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000," \
        f"aformat=channel_layouts=stereo[aout]"
    body = work / "body.mp4"
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
         "-t", f"{dur:.3f}", "-r", FPS, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", body])
    ec = work / "end.png"
    ov.offer_end_card(Image.open(work / f"p{n - 1}.jpg"), W, H, "New Patient Assessment", "$175", "$49", "4.9 on Google",
                      "Dr. Morgan Gese, DPT, OCS · one-on-one", "ONLY 10 SPOTS THIS MONTH", "BOOK NOW",
                      "Richland, WA · no referral needed", logo=white_logo(), scarce_color=WARM).save(ec)
    endv = work / "end.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", END_S, "-i", ec, "-f", "lavfi", "-t", END_S,
         "-i", "anullsrc=r=48000:cl=stereo", "-vf", f"scale={W}:{H},setsar=1,format=yuv420p", "-r", FPS,
         "-c:v", "libx264", "-crf", "18", "-c:a", "aac", "-b:a", "160k", "-shortest", endv])
    full = work / f"{name}-9x16.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", body, "-i", endv, "-filter_complex",
         f"[0:v]fps={FPS},format=yuv420p,setsar=1[b];[1:v]fps={FPS},format=yuv420p,setsar=1[e];"
         f"[b][e]xfade=transition=fade:duration={XF}:offset={dur - XF:.3f}[v];"
         f"[0:a]afade=t=out:st={dur - 0.8:.3f}:d=0.8[a0];[a0][1:a]acrossfade=d={XF}:c1=nofade:c2=nofade[a]",
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-preset", "slow", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", full])
    web = OUT / f"{name}-web.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", full, "-vf", "scale=720:1280", "-c:v", "libx264", "-crf", "26",
         "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", web])
    run(["ffmpeg", "-v", "error", "-y", "-ss", "1.2", "-i", body, "-frames:v", "1", "-vf", "scale=720:1280",
         OUT / f"{name}_poster.jpg"])
    print(f"{web.name}: {web.stat().st_size / 1e6:.1f} MB, {dur + END_S - XF:.1f}s", flush=True)


if __name__ == "__main__":
    for k, v in AD.items():
        if len(sys.argv) < 2 or k in sys.argv[1:]:
            build(k, v)
