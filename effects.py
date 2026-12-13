"""
Paket Efek PRO untuk AutoClipper:
  - subtitle animasi (muncul membesar) + kata penting diberi warna
  - emoji otomatis sesuai kata ("serem" -> 😱, "anjir" -> 🤯, ...)
  - zoom tiba-tiba di momen penting (teriakan, kaget, suara keras)
  - sound effect: "whoosh" di awal klip, "boom" saat zoom
    (suara dibuat sendiri oleh program = bebas hak cipta; bisa diganti
     dengan file sendiri: efek/whoosh.wav dan efek/boom.wav)
  - progress bar di bawah layar
  - warna lebih hidup & lebih tajam
  - watermark teks / logo
"""
import re
import wave
from pathlib import Path

import numpy as np

APP_DIR = Path(__file__).resolve().parent
FX_DIR = APP_DIR / "efek"

# ---------------------------------------------------------------- kata kunci
EMOJI_RULES = [
    (r"\bseram|\bserem|\btakut|\bhorror|\bhoror|\bhantu|\bngeri", "😱"),
    (r"\bkaget|\bastaga|\bwaduh|\bloh\b|\blho\b|\bomg\b|\bwhat\b", "😨"),
    (r"\banjir|\banjay|\bwanjir|\bbuset|\bgila|\bgilak|\bparah|\binsane|\bcrazy", "🤯"),
    (r"\bngakak|\bwkwk|\bhaha|\blucu|\bkocak|\blol\b|\bfunny", "😂"),
    (r"\bmati\b|\bmeninggal|\bwasted|\bdead\b|\bdie\b|\btewas", "💀"),
    (r"\bsavage|\bmaniac|\bkill|\bmenang|\bwinner|\bvictory|\bbooyah|\bmantap|\bmantul|\bpanas", "🔥"),
    (r"\buang|\bduit|\bjuta|\bmiliar|\bcuan|\bmoney|\bmillion", "💰"),
    (r"\bkabur|\blari\b|\bngumpet|\bsembunyi|\brun\b", "🏃"),
    (r"\brahasia|\bsecret", "🤫"),
    (r"\bpenting|\bbahaya|\bawas|\bjangan", "⚠️"),
    (r"\bkenapa|\bgimana|\bbagaimana|\bwhy\b", "🤔"),
    (r"\bkeren|\bcool\b|\bpro\b|\bjago", "😎"),
    (r"\bcinta|\bsayang|\blove\b", "❤️"),
    (r"\bsedih|\bnangis|\bkasihan", "😭"),
    (r"\bmarah|\bkesel|\bemosi", "😡"),
    (r"\bmakan|\blapar|\benak\b", "😋"),
]
EMPHASIS = re.compile(
    r"\b(anjir|anjay|wanjir|buset|gila|gilak|parah|serem|seram|takut|kaget|astaga|savage|maniac|kill|"
    r"menang|rahasia|penting|bahaya|jangan|ternyata|uang|duit|juta|miliar|mati|kabur|tolong|awas|"
    r"wow|omg|wtf|crazy|insane|secret|never|money|million|wasted|headshot|clutch|booyah|winner)\b")
ZOOM_WORDS = re.compile(
    r"\b(anjir|anjay|wanjir|buset|astaga|kaget|gila|gilak|savage|maniac|tolong|awas|wtf|omg|"
    r"what|wasted|headshot|booyah|winner|kabur)\b")


def clip_words(segments, start, end, mapper=None):
    """Kata-kata di dalam klip dengan waktu keluaran (setelah jump cut)."""
    mp = mapper or (lambda t: t)
    out = []
    for s in segments:
        if s["end"] < start or s["start"] > end:
            continue
        for w in s.get("words") or []:
            if w["e"] <= start or w["s"] >= end:
                continue
            a = mp(max(w["s"], start) - start)
            b = mp(min(w["e"], end) - start)
            if b > a:
                out.append({"t0": a, "t1": b, "w": w["w"].strip()})
    return out


def plan(words, loud_db=None, clip_start=0.0, clip_end=0.0, mapper=None, total=0.0,
         max_emoji=6, max_zoom=5):
    """Tentukan kapan emoji muncul, kapan zoom & boom."""
    mp = mapper or (lambda t: t)
    emoji, zooms = [], []
    last_e = -99.0
    for w in words:
        lw = w["w"].lower()
        for pat, emo in EMOJI_RULES:
            if re.search(pat, lw):
                if w["t0"] - last_e >= 3.0 and len(emoji) < max_emoji:
                    emoji.append((w["t0"], min(total, w["t0"] + 1.6), emo))
                    last_e = w["t0"]
                break
    cands = []
    for w in words:
        lw = w["w"].lower()
        sc = 0.0
        if ZOOM_WORDS.search(lw):
            sc += 2.0
        if "!" in w["w"]:
            sc += 1.0
        if sc:
            cands.append((sc, w["t0"]))
    # suara paling keras di klip (teriakan, ledakan) juga memicu zoom
    if loud_db is not None and len(loud_db) and clip_end > clip_start:
        a, b = int(clip_start / 0.1), int(clip_end / 0.1)
        seg = np.asarray(loud_db[a:b])
        if len(seg) > 20:
            thr = max(np.percentile(seg, 97), np.median(seg) + 9.0)
            i = 0
            while i < len(seg):
                if seg[i] >= thr:
                    j = i
                    while j < len(seg) and seg[j] >= thr - 3:
                        j += 1
                    pk = i + int(np.argmax(seg[i:j]))
                    cands.append((1.5 + (seg[pk] - thr) / 6.0, mp(pk * 0.1)))
                    i = j + 5
                else:
                    i += 1
    cands.sort(reverse=True)
    for sc, t in cands:
        if t < 0.6 or t > total - 1.0:
            continue
        if all(abs(t - z) >= 4.0 for z in zooms):
            zooms.append(t)
        if len(zooms) >= max_zoom:
            break
    zooms.sort()
    return {"emoji": emoji, "zoom": zooms}


def zoom_filter(zooms, amount=0.12, w=1080, h=1920, focus_y=0.5):
    """Filter FFmpeg: zoom cepat (punch-in) lalu kembali. focus_y = titik fokus vertikal (0 atas .. 1 bawah)."""
    if not zooms:
        return ""
    up, hold, down = 0.10, 0.75, 0.35
    expr = "1"
    for t0 in reversed(zooms):
        a, b, c = t0 + up, t0 + up + hold, t0 + up + hold + down
        seg = (f"if(between(t,{t0:.3f},{a:.3f}),1+{amount}*(t-{t0:.3f})/{up},"
               f"if(between(t,{a:.3f},{b:.3f}),{1 + amount},"
               f"if(between(t,{b:.3f},{c:.3f}),1+{amount}*(1-(t-{b:.3f})/{down}),{expr})))")
        expr = seg
    return (f"scale=w='2*trunc({w / 2:.0f}*({expr}))':h='2*trunc({h / 2:.0f}*({expr}))':eval=frame:flags=bicubic,"
            f"crop={w}:{h}:(iw-{w})/2:(ih-{h})*{focus_y}")


# ---------------------------------------------------------------- emoji -> PNG
EMOJI_FONTS = [
    Path("C:/Windows/Fonts/seguiemj.ttf"),
    Path("/System/Library/Fonts/Apple Color Emoji.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"),
    Path("/usr/share/fonts/noto/NotoColorEmoji.ttf"),
]


def emoji_png(emo, size=230):
    """Gambar emoji berwarna (PNG transparan). None kalau font emoji tidak tersedia."""
    from PIL import Image, ImageDraw, ImageFont
    out_dir = FX_DIR / "emoji_cache"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / ("_".join(f"{ord(ch):x}" for ch in emo) + f"_{size}.png")
    if path.exists():
        return path
    for fp in EMOJI_FONTS:
        if not fp.exists():
            continue
        for fsize in (109, 136, 160, 96):  # Noto hanya bisa ukuran 109
            try:
                font = ImageFont.truetype(str(fp), fsize)
                canvas = Image.new("RGBA", (fsize * 2, fsize * 2), (0, 0, 0, 0))
                # digambar dengan "tinta" magenta: kalau hasilnya magenta, font tidak punya warna asli
                ImageDraw.Draw(canvas).text((fsize // 4, fsize // 4), emo, font=font, embedded_color=True,
                                            fill=(255, 0, 255, 255))
                bbox = canvas.getbbox()
                if not bbox:
                    continue
                img = canvas.crop(bbox)
                arr = np.asarray(img).astype(int)
                vis = arr[arr[..., 3] > 128]
                if len(vis) < 50:
                    continue
                magenta = ((vis[:, 0] > 200) & (vis[:, 1] < 60) & (vis[:, 2] > 200)).mean()
                if magenta > 0.5:
                    continue
                img.thumbnail((size, size), Image.LANCZOS)
                img.save(path)
                return path
            except Exception:
                continue
    return None


# ---------------------------------------------------------------- sound effects
def _write_wav(path, data, sr=44100):
    data = np.clip(data, -1, 1)
    st = (np.stack([data[:, 0], data[:, 1]], axis=1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(st.tobytes())


def ensure_sfx():
    """Buat whoosh.wav & boom.wav kalau belum ada (tidak menimpa file milik Anda)."""
    FX_DIR.mkdir(parents=True, exist_ok=True)
    sr = 44100
    rng = np.random.default_rng(7)
    wp, bp = FX_DIR / "whoosh.wav", FX_DIR / "boom.wav"
    if not wp.exists():
        n = int(0.55 * sr)
        t = np.linspace(0, 1, n)
        noise = rng.normal(0, 1, n)
        out = np.zeros(n)
        y = 0.0
        # filter low-pass yang frekuensinya naik lalu turun = bunyi "wuuush"
        cut = 0.02 + 0.25 * np.sin(np.pi * t) ** 2
        for i in range(n):
            y += cut[i] * (noise[i] - y)
            out[i] = y
        env = np.sin(np.pi * t) ** 1.5
        out = out / (np.abs(out).max() + 1e-9) * env * 0.9
        pan = t
        _write_wav(wp, np.stack([out * (1 - 0.6 * pan), out * (0.4 + 0.6 * pan)], axis=1), sr)
    if not bp.exists():
        n = int(1.1 * sr)
        t = np.arange(n) / sr
        freq = 40 + 90 * np.exp(-t * 7)
        phase = 2 * np.pi * np.cumsum(freq) / sr
        body = np.sin(phase) * np.exp(-t * 3.2)
        click = rng.normal(0, 1, n) * np.exp(-t * 60) * 0.5
        out = np.tanh(2.2 * (body + click)) * 0.85
        _write_wav(bp, np.stack([out, out], axis=1), sr)
    return wp, bp


def color_filter():
    return "eq=contrast=1.06:saturation=1.22:gamma=1.02,unsharp=5:5:0.55:3:3:0"


# ---------------------------------------------------------------- LUT (.cube)
LUT_DIR = FX_DIR / "lut"
SETTINGS = FX_DIR / "settings.json"


def lut_list():
    LUT_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(p.name for p in LUT_DIR.glob("*.cube"))  # LUT bawaan (_auto) tidak ikut terdaftar


def lut_valid(path):
    """Cek file .cube: harus punya LUT_3D_SIZE dan jumlah baris data yang cocok."""
    try:
        size, rows = None, 0
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                t = line.strip()
                if not t or t.startswith("#"):
                    continue
                if t.upper().startswith("LUT_3D_SIZE"):
                    size = int(t.split()[1])
                elif t.upper().startswith("LUT_1D_SIZE"):
                    return False, "LUT 1D tidak didukung, pakai LUT 3D"
                elif t[0].isdigit() or t[0] in "-.":
                    rows += 1
        if not size:
            return False, "bukan file LUT 3D (.cube) yang valid"
        if rows < size ** 3:
            return False, f"data LUT kurang ({rows} dari {size ** 3} baris)"
        return True, f"LUT {size}³"
    except Exception as e:
        return False, str(e)


def lut_import(src):
    """Salin file .cube ke efek/lut dan kembalikan namanya."""
    import shutil
    ok, msg = lut_valid(src)
    if not ok:
        raise ValueError(f"File LUT tidak bisa dipakai: {msg}")
    LUT_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w\-. ]", "", Path(src).name).strip() or "lut.cube"
    if not name.lower().endswith(".cube"):
        name += ".cube"
    shutil.copy(src, LUT_DIR / name)
    return name


def load_settings():
    import json
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(**kw):
    import json
    d = load_settings()
    d.update(kw)
    FX_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- LUT otomatis (sesuai suasana)
# LUT bawaan dibuat sendiri oleh program (bebas hak cipta), disimpan di efek/lut/_auto
MOODS = {
    "horor": "Horor (teal gelap, dingin)",
    "aksi": "Aksi (kontras tajam, warna kuat)",
    "lucu": "Lucu / hangat (cerah, hangat)",
    "malam": "Malam (bayangan diangkat, sejuk)",
    "natural": "Natural (sedikit kontras & hangat)",
}
MOOD_WORDS = {
    "horor": r"\bseram|\bserem|\btakut|\bhorror|\bhoror|\bhantu|\bngeri|\bkaget|\bastaga|\bmerinding|\bsetan|\bjumpscare|\bscary",
    "lucu": r"\bngakak|\bwkwk|\bhaha|\bhehe|\blucu|\bkocak|\blol\b|\bngakak|\bfunny|\blawak",
    "aksi": r"\bkill|\bsavage|\bmaniac|\btembak|\bheadshot|\bwar\b|\bperang|\bkejar|\bkabur|\bclutch|\bbooyah|\bwinner|\bmenang|\blawan",
}


def _clamp(x):
    return np.clip(x, 0.0, 1.0)


def _grade(mood, R, G, B):
    l = 0.2126 * R + 0.7152 * G + 0.0722 * B
    if mood == "horor":
        R, G, B = [l + 0.55 * (c - l) for c in (R, G, B)]
        sh = (1 - l) ** 2
        R, G, B = R - 0.08 * sh, G + 0.03 * sh, B + 0.10 * sh
        R, G, B = [_clamp(c) ** 1.18 * 0.96 for c in (R, G, B)]
    elif mood == "aksi":
        R, G, B = [l + 1.28 * (c - l) for c in (R, G, B)]
        R, G, B = [_clamp(c) for c in (R, G, B)]
        R, G, B = [c + 0.10 * np.sin(np.pi * (c - 0.5)) for c in (R, G, B)]  # S-curve kontras
        hi = l ** 2
        R, G, B = R + 0.03 * hi, G + 0.01 * hi, B - 0.02 * hi
    elif mood == "lucu":
        R, G, B = [l + 1.15 * (c - l) for c in (R, G, B)]
        R, G, B = R * 1.04 + 0.02, G * 1.01 + 0.015, B * 0.95
        R, G, B = [_clamp(c) ** 0.92 for c in (R, G, B)]
    elif mood == "malam":
        R, G, B = [_clamp(c) ** 0.8 for c in (R, G, B)]  # angkat bayangan
        R, G, B = R * 0.97, G * 1.0, B * 1.05
        R, G, B = [l + 1.1 * (c - l) for c in (R, G, B)]
    else:  # natural
        R, G, B = [l + 1.1 * (c - l) for c in (R, G, B)]
        R, G, B = [c + 0.05 * np.sin(np.pi * (_clamp(c) - 0.5)) for c in (R, G, B)]
        R, G, B = R * 1.02, G, B * 0.98
    return _clamp(R), _clamp(G), _clamp(B)


def preset_lut(mood, size=33):
    """Buat (sekali) file LUT bawaan untuk suasana tertentu dan kembalikan path-nya."""
    d = LUT_DIR / "_auto"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{mood}.cube"
    if path.exists():
        return str(path)
    t = np.linspace(0, 1, size)
    B, G, R = np.meshgrid(t, t, t, indexing="ij")  # urutan .cube: R berubah paling cepat
    R2, G2, B2 = _grade(mood, R, G, B)
    data = np.stack([R2.ravel(), G2.ravel(), B2.ravel()], axis=1)
    head = f'TITLE "AutoClipper {mood}"\nLUT_3D_SIZE {size}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n'
    body = "\n".join(f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in data)
    path.write_text(head + body + "\n", encoding="utf-8")
    return str(path)


def frame_stats(video, start, end, samples=5):
    """Rata-rata kecerahan (0-1) & saturasi (0-1) beberapa frame di rentang klip."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    vals, sats = [], []
    for k in range(samples):
        t = start + (end - start) * (k + 0.5) / samples
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok:
            continue
        hsv = cv2.cvtColor(cv2.resize(fr, (160, 90)), cv2.COLOR_BGR2HSV)
        vals.append(hsv[..., 2].mean() / 255.0)
        sats.append(hsv[..., 1].mean() / 255.0)
    cap.release()
    if not vals:
        return 0.5, 0.4
    return float(np.mean(vals)), float(np.mean(sats))


def detect_mood(text, brightness, saturation, content="", action_level=0.0):
    """Pilih suasana klip dari kata-kata + gambar. Kembalikan (mood, alasan)."""
    low = (text or "").lower()
    hits = {m: len(re.findall(p, low)) for m, p in MOOD_WORDS.items()}
    dark = brightness < 0.30
    # "kabur / tolong / ngumpet" di klip yang ada kata seram = ketakutan, bukan aksi
    fear = len(re.findall(r"\bkabur|\blari\b|\btolong|\bngumpet|\bsembunyi|\bjangan\b", low))
    if hits["horor"] >= 1 and hits["horor"] + fear >= 2:
        return "horor", f"kata seram ×{hits['horor']}" + (f", panik ×{fear}" if fear else "") + (", gambar gelap" if dark else "")
    if hits["horor"] >= 2 or (hits["horor"] >= 1 and dark):
        return "horor", f"kata seram ×{hits['horor']}" + (", gambar gelap" if dark else "")
    if hits["lucu"] >= 2 and hits["lucu"] >= hits["aksi"]:
        return "lucu", f"tawa/lucu ×{hits['lucu']}"
    if hits["aksi"] >= 2 or action_level > 1.0 or (content.startswith("Game") and saturation > 0.25):
        return "aksi", "aksi/game" + (f", kata aksi ×{hits['aksi']}" if hits["aksi"] else "")
    if dark:
        return "malam", f"gambar gelap ({int(brightness * 100)}%)"
    if hits["lucu"]:
        return "lucu", "suasana santai/lucu"
    return "natural", "netral"
