"""
Cover / thumbnail otomatis untuk tiap klip (1080x1920 JPG):
  - ambil frame paling tajam di sekitar momen puncak (teriakan / kaget / suara terkeras)
  - beri judul besar (kata kunci disorot warna) di area aman, plus label PART kalau seri
"""
import re
import subprocess
from pathlib import Path

NO_WINDOW = 0x08000000 if __import__("os").name == "nt" else 0

FONT_CANDIDATES = [
    "C:/Windows/Fonts/ariblk.ttf",     # Arial Black
    "C:/Windows/Fonts/impact.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _font(size):
    from PIL import ImageFont
    for f in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _grab(ffmpeg, video, t, out):
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0, t):.3f}", "-i", str(video),
                    "-frames:v", "1", "-q:v", "2", str(out)], capture_output=True, creationflags=NO_WINDOW)
    return Path(out).exists()


def best_frame(ffmpeg, video, t_peak, tmpdir):
    """Frame paling tajam (bukan blur karena gerakan) di sekitar t_peak."""
    import cv2
    best, best_sc = None, -1
    for i, dt in enumerate((-0.5, -0.25, 0.0, 0.25, 0.5)):
        p = Path(tmpdir) / f"_cv{i}.jpg"
        if not _grab(ffmpeg, video, t_peak + dt, p):
            continue
        img = cv2.imread(str(p))
        if img is None:
            continue
        g = cv2.cvtColor(cv2.resize(img, (360, 640)), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(g, cv2.CV_64F).var()
        bright = g.mean()
        sc = sharp * (0.6 if bright < 40 else 1.0)
        if sc > best_sc:
            best, best_sc = p, sc
    return best


def _wrap(draw, words, font, maxw):
    lines, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if cur and draw.textlength(test, font=font) > maxw:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def make_cover(ffmpeg, video, out_jpg, title, highlight="", t_peak=1.0, part=None, accent=(236, 72, 153)):
    from PIL import Image, ImageDraw, ImageFilter
    tmpdir = Path(out_jpg).parent
    src = best_frame(ffmpeg, video, t_peak, tmpdir)
    if not src:
        return None
    im = Image.open(src).convert("RGB").resize((1080, 1920))
    for p in tmpdir.glob("_cv*.jpg"):
        try:
            p.unlink()
        except Exception:
            pass
    # warna sedikit lebih "pop"
    from PIL import ImageEnhance
    im = ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(1.25)).enhance(1.08)

    words = re.sub(r"\s+", " ", re.sub(r"\(Part \d+\)", "", title)).strip().upper().split(" ")
    hl = re.sub(r"[^\w]", "", (highlight or "").upper())
    draw = ImageDraw.Draw(im)
    size = 128 if len(words) <= 4 else 112 if len(words) <= 7 else 96
    while True:
        font = _font(size)
        lines = _wrap(draw, words, font, 900)
        if len(lines) <= 3 or size <= 64:
            break
        size -= 8
    lh = int(size * 1.18)
    block_h = lh * len(lines)
    top = 1060 - block_h // 2  # tengah area aman (di bawah facecam, di atas caption aplikasi)

    # pita gelap di belakang judul supaya terbaca (dan menutupi subtitle di frame)
    band = Image.new("L", (1080, 1920), 0)
    bd = ImageDraw.Draw(band)
    bd.rectangle((0, top - 70, 1080, top + block_h + 70), fill=205)
    band = band.filter(ImageFilter.GaussianBlur(40))
    im = Image.composite(Image.new("RGB", im.size, (8, 6, 14)), im, band)
    draw = ImageDraw.Draw(im)

    y = top
    for line in lines:
        widths = [draw.textlength(w, font=font) for w in line]
        space = draw.textlength(" ", font=font)
        x = (1080 - (sum(widths) + space * (len(line) - 1))) / 2
        for w, wd in zip(line, widths):
            if hl and re.sub(r"[^\w]", "", w) == hl:
                pad = int(size * 0.14)
                draw.rounded_rectangle((x - pad, y - pad * 0.4, x + wd + pad, y + size + pad * 0.6),
                                       radius=int(size * 0.18), fill=accent)
                draw.text((x, y), w, font=font, fill=(255, 255, 255))
            else:
                draw.text((x, y), w, font=font, fill=(255, 255, 255), stroke_width=max(4, size // 14),
                          stroke_fill=(0, 0, 0))
            x += wd + space
        y += lh

    if part:
        f2 = _font(58)
        txt = part
        tw = draw.textlength(txt, font=f2)
        x0, y0 = (1080 - tw) / 2 - 34, max(250, top - 190)  # tepat di atas judul, tidak menutupi wajah
        draw.rounded_rectangle((x0, y0, x0 + tw + 68, y0 + 92), radius=46, fill=(255, 214, 10))
        draw.text((x0 + 34, y0 + 14), txt, font=f2, fill=(20, 16, 30))
    im.save(out_jpg, quality=92)
    return out_jpg
