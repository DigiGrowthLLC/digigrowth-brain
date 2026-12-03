"""End Range Performance & Recovery blueprint: the 3 "your own content" ads, three different formats
(Dylan 2026-12-01 on Evolve: music-only exercise reels look weak and "all three look similar").
  own-meniscus  her talking-head reel (DXasSbJgZ8y, knee catching/locking tip, her own voice): 6.45-24.40 + 36.85-42.10,
                her burned-in story text kept (top), word captions added at the bottom (her text isn't a transcript),
                hook card 0-3s, name lower-third, offer end card. Her "send me a DM" text comes at ~88s, cut.
  own-tour      fast-cut clinic tour: her day-in-the-life reel (DWbh_JkAY3X: End Range sign + dry needling, 7.5-42s
                has no text) + her website photoshoot, hard cuts, one-line kinetic captions, name card at the end.
  own-reviews   review-led: white Google-style review cards (real reviews) over dimmed photos, fixed title band.
All end on the same $175 -> $49 offer end card (her real eval price is $175 on Jane). Music beds for tour/reviews are
her own reels' Instagram audio (Dcl7TamhhVc, DdxBR3-slnV): fine for the preview, swap for licensed audio before running.
Expects vids/<id>.mp4 (+ .words.json from faster-whisper) and site/*.jpg (endrangeperformance.com/assets/images/).
Usage: python scripts/build_own.py [own-meniscus] [own-tour] [own-reviews]   (run from the blueprint folder)"""
import json, pathlib, subprocess, sys
from PIL import Image, ImageDraw, ImageFilter
P = pathlib.Path(__file__).resolve().parent.parent
REPO = pathlib.Path(r"C:/Users/dylan/Videos/Business/AI Agents/DigiGrowth-Brain")
sys.path.insert(0, str(REPO / "media-buying-agent/tools"))
import ad_overlays as ov  # noqa: E402

CARD, ACC, WARM = (14, 18, 20), (0, 181, 197), (178, 236, 242)
ov.set_palette(card=CARD, accent=ACC, panel=(22, 30, 33))
W, H, FPS, END_S, XF = 1080, 1920, 30, 4.0, 0.35
V, SITE, OUT, WORK = P / "vids", P / "site", P / "ads", P / "own_work"
OUT.mkdir(exist_ok=True); WORK.mkdir(exist_ok=True)
NAME = ("Dr. Lindsey Meeks, PT, DPT", "End Range Performance & Recovery")
BLACK = ov.F + "seguibl.ttf"

# site photo -> focus (x, y) fractions for the 9:16 crop
PH = {
    "dr-lindsey-meeks-headshot": (0.5, 0.45),
    "dr-meeks-client-dog-symmetry": (0.45, 0.55),
    "dry-needling-treatment-photo": (0.55, 0.45),
    "hero-lindsey-meeks-pt": (0.5, 0.5),
    "modality-cupping": (0.5, 0.5),
    "modality-dry-needling": (0.55, 0.45),
    "modality-manual-therapy": (0.5, 0.55),
    "modality-movement-mobility": (0.5, 0.55),
    "pillar-performance-recovery": (0.55, 0.55),
    "pillar-physical-therapy": (0.4, 0.5),
    "pillar-wellness-care": (0.45, 0.55),
    "services-header-bg": (0.55, 0.5),
}


def run(cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def crop916(pid, out):
    im = Image.open(SITE / f"{pid}.jpg").convert("RGB")
    fx, fy = PH[pid]
    w, h = im.size
    cw, ch = (w, int(w * 16 / 9)) if w * 16 / 9 <= h else (int(h * 9 / 16), h)
    x = min(max(int(fx * w - cw / 2), 0), w - cw)
    y = min(max(int(fy * h - ch / 2), 0), h - ch)
    im.crop((x, y, x + cw, y + ch)).resize((W * 2, H * 2), Image.LANCZOS).save(out, quality=92)
    return out


def white_logo():
    out = WORK / "logo_white.png"
    lg = Image.open(P / "logo.png").convert("RGBA")
    Image.merge("RGBA", (*[Image.new("L", lg.size, 255)] * 3, lg.getchannel("A"))).save(out)
    return out


def end_video(bg_img, work):
    ec = work / "end.png"
    ov.offer_end_card(bg_img, W, H, "New Patient Assessment", "$175", "$49", "5.0 on Google",
                      "Dr. Lindsey Meeks, PT, DPT · one-on-one", "ONLY 10 SPOTS THIS MONTH", "BOOK NOW",
                      "Fort Lauderdale · no referral needed", logo=white_logo(), scarce_color=WARM).save(ec)
    endv = work / "end.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", END_S, "-i", ec, "-f", "lavfi", "-t", END_S,
         "-i", "anullsrc=r=48000:cl=stereo", "-vf", f"scale={W}:{H},setsar=1,format=yuv420p", "-r", FPS,
         "-c:v", "libx264", "-crf", "18", "-c:a", "aac", "-b:a", "160k", "-shortest", endv])
    return endv


def finish(name, work, body, dur, bg_img, fade_audio=0.8, poster_at=1.0):
    endv = end_video(bg_img, work)
    full = work / f"{name}-9x16.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", body, "-i", endv, "-filter_complex",
         f"[0:v]fps={FPS},format=yuv420p,setsar=1[b];[1:v]fps={FPS},format=yuv420p,setsar=1[e];"
         f"[b][e]xfade=transition=fade:duration={XF}:offset={dur - XF:.3f}[v];"
         f"[0:a]afade=t=out:st={dur - fade_audio:.3f}:d={fade_audio}[a0];[a0][1:a]acrossfade=d={XF}:c1=nofade:c2=nofade[a]",
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-preset", "slow", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", full])
    web = OUT / f"{name}-web.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", full, "-vf", "scale=720:1280", "-c:v", "libx264", "-crf", "26",
         "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", web])
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{poster_at}", "-i", body, "-frames:v", "1", "-vf", "scale=720:1280",
         OUT / f"{name}_poster.jpg"])
    print(f"{web.name}: {web.stat().st_size / 1e6:.1f} MB, {dur + END_S - XF:.1f}s", flush=True)


# ---------------------------------------------------------------- talking head
def meniscus():
    name, src = "own-meniscus", "DXasSbJgZ8y"
    work = WORK / name; work.mkdir(exist_ok=True)
    segs = [(6.45, 24.40), (36.85, 42.10)]
    words = json.load(open(V / f"{src}.words.json", encoding="utf-8"))
    tl, off = [], 0.0
    for a, b in segs:
        for x in words:
            if x["s"] >= a - 0.05 and x["e"] <= b + 0.15:
                tl.append((max(x["s"], a) - a + off, min(x["e"], b) - a + off, x["w"].strip()))
        off += b - a
    dur = off
    fixes = {"they're meniscus": "their meniscus", "So if": "If"}
    chunks = []
    for s, e, t in ov.chunk_words(tl, 3):
        for k, v in fixes.items():
            t = t.replace(k, v)
        chunks.append((s, e, t))
    ass = work / "caps.ass"
    ov.write_ass(ass, W, H, [c for c in chunks if c[0] >= 2.9], 76, 250)
    ov.hook_card(W, H, "Knee catching or locking up? Don't push through it.", int(H * 0.17), size=62).save(work / "hook.png")
    ov.lower_third(W, H, NAME[0], NAME[1], int(H * 0.56)).save(work / "name.png")
    inputs, parts = [], []
    for i, (a, b) in enumerate(segs):
        d = b - a
        inputs += ["-ss", f"{a}", "-t", f"{d:.3f}", "-i", V / f"{src}.mp4"]
        parts.append(f"[{i}:v]scale={W}:{H},setsar=1,fps={FPS},trim=duration={d:.3f},setpts=PTS-STARTPTS[v{i}];"
                     f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={d:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d=0.04,afade=t=out:st={max(d - 0.07, 0):.3f}:d=0.07[a{i}]")
    n = len(segs)
    inputs += ["-i", work / "hook.png", "-i", work / "name.png"]
    assp = str(ass).replace("\\", "/").replace(":", r"\:")
    fc = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac];" \
        f"[vc][{n}:v]overlay=0:0:enable='lt(t,3.0)'[vh];" \
        f"[vh][{n + 1}:v]overlay=0:0:enable='between(t,3.3,7.3)'[vn];" \
        f"[vn]subtitles='{assp}'[vout];[ac]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]"
    body = work / "body.mp4"
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
         "-r", FPS, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", body])
    finish(name, work, body, dur, Image.open(crop916("dr-lindsey-meeks-headshot", work / "endbg.jpg")),
           fade_audio=0.25, poster_at=4.3)


# ---------------------------------------------------------------- tour / reviews helpers
def seg_video(out, src, start, dur, dim=0.0):
    dm = f",eq=brightness={-dim}" if dim else ""
    run(["ffmpeg", "-v", "error", "-y", "-ss", start, "-t", dur, "-i", src, "-an", "-vf",
         f"scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS}{dm},format=yuv420p", "-c:v", "libx264", "-crf", "17",
         "-preset", "fast", out])


def seg_photo(out, pid, dur, i, dim=0.0):
    jp = crop916(pid, out.with_suffix(".jpg"))
    fr = int(dur * FPS)
    z = f"1+0.10*on/{fr}" if i % 2 == 0 else f"1.10-0.10*on/{fr}"
    dm = f",eq=brightness={-dim}" if dim else ""
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", dur, "-i", jp, "-vf",
         f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={fr}:s={W}x{H}:fps={FPS},setsar=1{dm},format=yuv420p",
         "-t", dur, "-c:v", "libx264", "-crf", "17", "-preset", "fast", out])
    return jp


def kinetic(text, y=0.66, size=104):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = ov.font(BLACK, size)
    lines = ov.wrap(d, text, f, W - 150)
    lh = int(size * 1.08)
    top = int(H * y) - lh * len(lines) // 2
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    for k, ln in enumerate(lines):
        sd.text((76, top + k * lh + 6), ln, font=f, fill=(0, 0, 0, 200))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14)))
    d.rectangle((76, top - 34, 196, top - 22), fill=ACC + (255,))
    for k, ln in enumerate(lines):
        d.text((72, top + k * lh), ln, font=f, fill=(255, 255, 255, 255))
    return im


def review_card(name, text, y=0.62):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fn, ft, fs, fsm = ov.font(ov.BOLD, 46), ov.font(ov.REG, 44), ov.font("C:/Windows/Fonts/seguisym.ttf", 46), ov.font(ov.SEMI, 30)
    x0, x1 = 70, W - 70
    lines = ov.wrap(d, "\u201c" + text + "\u201d", ft, x1 - x0 - 100)
    h = 60 + 96 + 30 + 62 * len(lines) + 56
    top = int(H * y) - h // 2
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, top + 14, x1, top + h + 14), 36, fill=(0, 0, 0, 150))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22)))
    d.rounded_rectangle((x0, top, x1, top + h), 36, fill=(255, 255, 255, 255))
    ax, ay = x0 + 50, top + 56
    d.ellipse((ax, ay, ax + 96, ay + 96), fill=ACC + (255,))
    d.text((ax + 48, ay + 48), name[0], font=ov.font(ov.BOLD, 52), fill=(255, 255, 255), anchor="mm")
    d.text((ax + 122, ay + 2), name, font=fn, fill=(20, 24, 26))
    d.text((ax + 122, ay + 54), "\u2605\u2605\u2605\u2605\u2605", font=fs, fill=(251, 188, 4))
    d.text((ax + 122 + d.textlength("\u2605" * 5, font=fs) + 18, ay + 62), "Google review", font=fsm, fill=(120, 126, 128))
    yy = top + 60 + 96 + 30
    for ln in lines:
        d.text((x0 + 50, yy), ln, font=ft, fill=(40, 44, 46))
        yy += 62
    return im


def title_band(title, sub):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grad = Image.new("L", (1, 560))
    for yy in range(560):
        grad.putpixel((0, yy), int(215 * (1 - yy / 560) ** 1.4))
    band = Image.new("RGBA", (W, 560), CARD + (255,))
    band.putalpha(grad.resize((W, 560)))
    im.alpha_composite(band, (0, 0))
    d = ImageDraw.Draw(im)
    size = 64
    while d.textlength(title, font=ov.font(BLACK, size)) > W - 100:
        size -= 2
    d.text((W / 2, 150), title, font=ov.font(BLACK, size), fill=(255, 255, 255), anchor="ma")
    sf, s2 = ov.font("C:/Windows/Fonts/seguisym.ttf", 44), ov.font(ov.SEMI, 40)
    wst, wtx = d.textlength("\u2605" * 5, font=sf), d.textlength("  " + sub, font=s2)
    x = W / 2 - (wst + wtx) / 2
    d.text((x, 262), "\u2605" * 5, font=sf, fill=(251, 188, 4))
    d.text((x + wst, 266), "  " + sub, font=s2, fill=(220, 236, 238))
    return im


def assemble(name, work, segs, overlays, music, end_bg):
    files = []
    for i, (kind, args, dur) in enumerate(segs):
        f = work / f"s{i:02d}.mp4"
        if kind == "vid":
            seg_video(f, args[0], args[1], dur, *args[2:])
        else:
            seg_photo(f, args[0], dur, i, *args[1:])
        files.append(f)
    dur = sum(s[2] for s in segs)
    inputs = sum((["-i", f] for f in files), [])
    n = len(files)
    fc = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[c0]"
    cur = "c0"
    for k, (png, t0, t1, fade) in enumerate(overlays):
        inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", png]
        j = n + k
        src = f"{j}:v"
        if fade:
            fc += f";[{j}:v]format=rgba,fade=t=in:st={t0:.2f}:d=0.3:alpha=1[o{k}]"
            src = f"o{k}"
        fc += f";[{cur}][{src}]overlay=0:0:enable='between(t,{t0:.2f},{t1:.2f})'[c{k + 1}]"
        cur = f"c{k + 1}"
    inputs += ["-stream_loop", "-1", "-i", V / f"{music}.mp4"]
    m = n + len(overlays)
    fc += f";[{m}:a]atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo[aout]"
    body = work / "body.mp4"
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", f"[{cur}]", "-map", "[aout]",
         "-t", f"{dur:.3f}", "-r", FPS, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", body])
    finish(name, work, body, dur, Image.open(crop916(end_bg, work / "endbg.jpg")))


def tour():
    work = WORK / "own-tour"; work.mkdir(exist_ok=True)
    clinic = V / "DWbh_JkAY3X.mp4"
    segs = [
        ("vid", (clinic, 8.0), 2.4),                          # End Range sign, dry needling a patient's legs
        ("img", ("pillar-physical-therapy",), 1.8),           # coaching cable work on the gym floor
        ("img", ("modality-dry-needling",), 1.5),
        ("img", ("modality-cupping",), 1.5),
        ("vid", (clinic, 24.6), 1.7),                         # needling a patient's back
        ("img", ("pillar-wellness-care",), 1.8),              # coaching a kettlebell deadlift
        ("img", ("hero-lindsey-meeks-pt",), 2.2),             # hands-on knee work under the sign
        ("img", ("dr-lindsey-meeks-headshot",), 3.4),
    ]
    caps = ["This isn't a typical PT clinic.", "It's inside a training gym.", "Dry needling.", "Cupping.",
            "Hands-on work.", "Real strength training.", "A full hour, one-on-one.", None]
    overlays, t = [], 0.0
    for k, ((_, _, dur), cap) in enumerate(zip(segs, caps)):
        if cap:
            p = work / f"cap{k}.png"
            kinetic(cap, y=0.70 if k else 0.66, size=110 if len(cap) < 14 else 92).save(p)
            overlays.append((p, t, t + dur, False))
        t += dur
    nm = work / "name.png"
    ov.lower_third(W, H, NAME[0], NAME[1], int(H * 0.74)).save(nm)
    overlays.append((nm, t - 3.4 + 0.3, t, True))
    assemble("own-tour", work, segs, overlays, "Dcl7TamhhVc", "dr-lindsey-meeks-headshot")


def reviews():
    work = WORK / "own-reviews"; work.mkdir(exist_ok=True)
    clinic = V / "DWbh_JkAY3X.mp4"
    segs = [
        ("vid", (clinic, 9.0, 0.12), 1.6),
        ("img", ("dry-needling-treatment-photo", 0.12), 4.6),
        ("img", ("modality-manual-therapy", 0.12), 4.6),
        ("img", ("pillar-wellness-care", 0.12), 4.6),
        ("img", ("dr-lindsey-meeks-headshot", 0.06), 2.6),
    ]
    rv = [("Sadhu", "I booked the sessions due to having neck issues from MMA practice. I started feeling relief and less "
                    "pain after my first session... After a couple more sessions I felt back at 100% with no pain."),
          ("Tammy", "I had a torn meniscus, major hip pain and my back was extremely bad... She takes the time to listen "
                    "to you and explain what is going on in your body."),
          ("Mike", "Being a national champion powerlifter, I push my body to its limit often. Lindsey always goes out of "
                   "her way to help me work through my setbacks so I can keep training.")]
    tb = work / "title.png"
    title_band("What her patients say", "5.0 on Google · Fort Lauderdale").save(tb)
    total = sum(s[2] for s in segs)
    overlays = [(tb, 0.0, total, False)]
    t = segs[0][2]
    for k, (nm, tx) in enumerate(rv):
        p = work / f"rv{k}.png"
        review_card(nm, tx).save(p)
        overlays.append((p, t + 0.15, t + segs[k + 1][2], True))
        t += segs[k + 1][2]
    nm = work / "name.png"
    ov.lower_third(W, H, NAME[0], NAME[1], int(H * 0.74)).save(nm)
    overlays.append((nm, t + 0.2, total, True))
    assemble("own-reviews", work, segs, overlays, "DdxBR3-slnV", "dr-lindsey-meeks-headshot")


if __name__ == "__main__":
    todo = sys.argv[1:] or ["own-meniscus", "own-tour", "own-reviews"]
    if "own-meniscus" in todo:
        meniscus()
    if "own-tour" in todo:
        tour()
    if "own-reviews" in todo:
        reviews()
