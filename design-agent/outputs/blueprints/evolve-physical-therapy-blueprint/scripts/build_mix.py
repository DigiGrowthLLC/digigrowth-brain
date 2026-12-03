"""Evolve PT blueprint: two ads in formats that differ from build_photo.py's photo story (Dylan 2026-12-01: "all three look similar").
  own-tour     fast-cut clinic tour: her clinic-tour reel footage (720p, clean 4.8-28s, no burned-in text) + her photoshoot
               (the push-up / side-plank reels only exist at 360p, too soft to cut in), hard cuts, big one-line kinetic captions, name card at the end.
  own-reviews  review-led: white Google-style review cards (initial avatar, stars, real review text) over dimmed photos,
               a fixed "what Richland patients say" title, three real 5-star reviews.
Both end on the same offer end card. Needs vids/DOpDvBWjiS__hd.mp4 (python -m yt_dlp -f "bv[height>=1280]+ba/b" ...),
vids/DP2PZuaESPi.mp4, vids/DO68xpUjuo5.mp4 and site_photos_full/.
Usage: python scripts/build_mix.py [own-tour] [own-reviews]   (run from the blueprint folder)"""
import pathlib, subprocess, sys
from PIL import Image, ImageDraw, ImageFilter
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_photo as bp  # noqa: E402  (palette, crops, end card helpers)
ov = bp.ov
W, H, FPS, END_S, XF = bp.W, bp.H, bp.FPS, bp.END_S, bp.XF
P, V, OUT = bp.P, bp.V, bp.OUT
WORK = P / "mix_work"; WORK.mkdir(exist_ok=True)
BLACK = ov.F + "seguibl.ttf"


def run(cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def seg_video(out, src, start, dur, crop=None, dim=0.0):
    cf = f"crop={crop}," if crop else ""
    dm = f",eq=brightness={-dim}" if dim else ""
    run(["ffmpeg", "-v", "error", "-y", "-ss", start, "-t", dur, "-i", src, "-an", "-vf",
         f"{cf}scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS}{dm},format=yuv420p", "-c:v", "libx264", "-crf", "17",
         "-preset", "fast", out])


def seg_photo(out, pid, dur, i, dim=0.0):
    jp = out.with_suffix(".jpg")
    bp.crop916(pid, jp)
    fr = int(dur * FPS)
    z = f"1+0.10*on/{fr}" if i % 2 == 0 else f"1.10-0.10*on/{fr}"
    dm = f",eq=brightness={-dim}" if dim else ""
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", dur, "-i", jp, "-vf",
         f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={fr}:s={W}x{H}:fps={FPS},setsar=1{dm},format=yuv420p",
         "-t", dur, "-c:v", "libx264", "-crf", "17", "-preset", "fast", out])
    return jp


def kinetic(text, y=0.66, size=104):
    """Big bold white line(s) with a soft shadow and an accent bar: the tour's caption style (not a card)."""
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
    d.rectangle((76, top - 34, 196, top - 22), fill=ov.GOLD + (255,))
    for k, ln in enumerate(lines):
        d.text((72, top + k * lh), ln, font=f, fill=(255, 255, 255, 255))
    return im


def review_card(name, text, y=0.64):
    """White Google-style review card: initial avatar, name, 5 stars, the review (real wording, trimmed with an ellipsis)."""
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
    d.ellipse((ax, ay, ax + 96, ay + 96), fill=(117, 168, 149, 255))
    d.text((ax + 48, ay + 48), name[0], font=ov.font(ov.BOLD, 52), fill=(255, 255, 255), anchor="mm")
    d.text((ax + 122, ay + 2), name, font=fn, fill=(24, 34, 30))
    d.text((ax + 122, ay + 54), "\u2605\u2605\u2605\u2605\u2605", font=fs, fill=(251, 188, 4))
    d.text((ax + 122 + d.textlength("\u2605" * 5, font=fs) + 18, ay + 62), "Google review", font=fsm, fill=(120, 128, 124))
    y = top + 60 + 96 + 30
    for ln in lines:
        d.text((x0 + 50, y), ln, font=ft, fill=(40, 44, 42))
        y += 62
    return im


def title_band(title, sub):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grad = Image.new("L", (1, 560))
    for yy in range(560):
        grad.putpixel((0, yy), int(215 * (1 - yy / 560) ** 1.4))
    band = Image.new("RGBA", (W, 560), (12, 18, 16, 255))
    band.putalpha(grad.resize((W, 560)))
    im.alpha_composite(band, (0, 0))
    d = ImageDraw.Draw(im)
    d.text((W / 2, 150), title, font=ov.font(BLACK, 64), fill=(255, 255, 255), anchor="ma")
    sf = ov.font("C:/Windows/Fonts/seguisym.ttf", 44)
    s2 = ov.font(ov.SEMI, 40)
    wst = d.textlength("\u2605" * 5, font=sf)
    wtx = d.textlength("  " + sub, font=s2)
    x = W / 2 - (wst + wtx) / 2
    d.text((x, 262), "\u2605" * 5, font=sf, fill=(251, 188, 4))
    d.text((x + wst, 266), "  " + sub, font=s2, fill=(225, 236, 230))
    return im


def assemble(name, work, segs, overlays, music, music_at=0.0):
    """segs: list of (kind, args, dur). overlays: list of (png, t0, t1, fade_in)."""
    files, last_jpg = [], None
    for i, (kind, args, dur) in enumerate(segs):
        f = work / f"s{i:02d}.mp4"
        if kind == "vid":
            seg_video(f, *args[:2], dur, *args[2:])
        else:
            last_jpg = seg_photo(f, args[0], dur, i, *args[1:])
        files.append(f)
    dur = sum(s[2] for s in segs)
    inputs = []
    for f in files:
        inputs += ["-i", f]
    n = len(files)
    fc = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[c0]"
    cur = "c0"
    for k, (png, t0, t1, fade) in enumerate(overlays):
        inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", png]
        j = n + k
        if fade:
            fc += f";[{j}:v]format=rgba,fade=t=in:st={t0:.2f}:d=0.3:alpha=1[o{k}]"
            src = f"o{k}"
        else:
            src = f"{j}:v"
        fc += f";[{cur}][{src}]overlay=0:0:enable='between(t,{t0:.2f},{t1:.2f})'[c{k + 1}]"
        cur = f"c{k + 1}"
    inputs += ["-ss", f"{music_at}", "-stream_loop", "-1", "-i", V / f"{music}.mp4"]
    m = n + len(overlays)
    fc += f";[{m}:a]atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo[aout]"
    body = work / "body.mp4"
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", f"[{cur}]", "-map", "[aout]",
         "-t", f"{dur:.3f}", "-r", FPS, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", body])
    ec = work / "end.png"
    bgimg = Image.open(last_jpg) if last_jpg else Image.open(bp.SRC.glob("bc5a75_6959b0*").__next__())
    ov.offer_end_card(bgimg, W, H, "New Patient Assessment", "$175", "$49", "4.9 on Google",
                      "Dr. Morgan Gese, DPT, OCS · one-on-one", "ONLY 10 SPOTS THIS MONTH", "BOOK NOW",
                      "Richland, WA · no referral needed", logo=bp.white_logo(), scarce_color=bp.WARM).save(ec)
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
    run(["ffmpeg", "-v", "error", "-y", "-ss", "1.0", "-i", body, "-frames:v", "1", "-vf", "scale=720:1280",
         OUT / f"{name}_poster.jpg"])
    print(f"{web.name}: {web.stat().st_size / 1e6:.1f} MB, {dur + END_S - XF:.1f}s", flush=True)


def tour():
    work = WORK / "own-tour"; work.mkdir(exist_ok=True)
    clinic = V / "DOpDvBWjiS__hd.mp4"
    segs = [
        ("vid", (clinic, 5.0), 2.4),                       # turf walk-in
        ("vid", (clinic, 17.0), 1.6),                      # kettlebell wall
        ("img", ("8bcaef",), 1.6),                         # coaching a deadlift
        ("vid", (clinic, 12.2), 1.6),                      # turf + lines
        ("img", ("587e74",), 2.0),                         # banded hip work
        ("img", ("554351",), 2.0),                         # coaching a squat
        ("vid", (clinic, 26.4, None, 0.0), 1.8),           # treatment table
        ("img", ("6959b0",), 3.4),                         # headshot
    ]
    caps = ["This isn't a typical PT clinic.", "Kettlebells.", "Barbells.", "Turf.", "Real training.",
            "Built around how you train.", "A full hour, one-on-one.", None]
    overlays, t = [], 0.0
    for k, ((_, _, dur), cap) in enumerate(zip(segs, caps)):
        if cap:
            p = work / f"cap{k}.png"
            kinetic(cap, y=0.70 if k else 0.66, size=110 if len(cap) < 14 else 92).save(p)
            overlays.append((p, t, t + dur, False))
        t += dur
    nm = work / "name.png"
    ov.lower_third(W, H, bp.NAME[0], bp.NAME[1], int(H * 0.74)).save(nm)
    overlays.append((nm, t - 3.4 + 0.3, t, True))
    assemble("own-tour", work, segs, overlays, "DOpDvBWjiS__hd")


def reviews():
    work = WORK / "own-reviews"; work.mkdir(exist_ok=True)
    clinic = V / "DOpDvBWjiS__hd.mp4"
    segs = [
        ("vid", (clinic, 26.4, None, 0.12), 1.6),
        ("img", ("7e1f74", 0.12), 4.4),
        ("img", ("dc6db7", 0.12), 4.4),
        ("img", ("005e94", 0.12), 4.4),
        ("img", ("6959b0", 0.06), 2.6),
    ]
    rv = [("Casey", "I went to Morgan for Achilles tendonitis. She took the time to figure out what was going on... "
                    "We also did some dry needling, which was super weird, but it really helped knock the inflammation down."),
          ("Mark", "I had a soft tissue injury to my knee that would not go away on its own. "
                   "With Dr Gese's treatment and knowledge I am 100 per cent healed."),
          ("Abby", "She gives her clients attentive, personal, and exceptional care that is truly life changing.")]
    tb = work / "title.png"
    title_band("What Richland patients say", "4.9 on Google").save(tb)
    total = sum(s[2] for s in segs)
    overlays = [(tb, 0.0, total, False)]
    t = segs[0][2]
    for k, (nm, tx) in enumerate(rv):
        p = work / f"rv{k}.png"
        review_card(nm, tx).save(p)
        overlays.append((p, t + 0.15, t + segs[k + 1][2], True))
        t += segs[k + 1][2]
    nm = work / "name.png"
    ov.lower_third(W, H, bp.NAME[0], bp.NAME[1], int(H * 0.74)).save(nm)
    overlays.append((nm, t + 0.2, total, True))
    assemble("own-reviews", work, segs, overlays, "DO68xpUjuo5")


if __name__ == "__main__":
    todo = sys.argv[1:] or ["own-tour", "own-reviews"]
    if "own-tour" in todo:
        tour()
    if "own-reviews" in todo:
        reviews()
