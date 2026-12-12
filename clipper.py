"""
AutoClipper PRO - aplikasi clipper gratis & offline.
Masukkan link (YouTube, TikTok, dll.) atau file video -> otomatis jadi
beberapa klip pendek vertikal 9:16 lengkap dengan subtitle, judul hook,
caption & hashtag.

Semua komponen open-source:
  yt-dlp (download), faster-whisper (transkripsi), OpenCV (deteksi wajah),
  FFmpeg (potong & render), Ollama (opsional, AI lokal untuk memilih momen viral).
"""
import os
import re
import sys
import json
import glob
import math
import shutil
import hashlib
import zipfile
import datetime
import subprocess
from collections import Counter
from pathlib import Path

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

APP_DIR = Path(__file__).resolve().parent
WORK_DIR = APP_DIR / "hasil"
CACHE_DIR = WORK_DIR / "_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# Windows: daftarkan DLL CUDA dari paket pip nvidia-* (agar GPU bisa dipakai)
# --------------------------------------------------------------------------
def _register_cuda_dlls():
    if os.name != "nt":
        return
    for sp in sys.path:
        nv = Path(sp) / "nvidia"
        if nv.is_dir():
            for bindir in nv.glob("*/bin"):
                try:
                    os.add_dll_directory(str(bindir))
                except Exception:
                    pass
                os.environ["PATH"] = str(bindir) + os.pathsep + os.environ.get("PATH", "")


_register_cuda_dlls()


# --------------------------------------------------------------------------
# FFmpeg
# --------------------------------------------------------------------------
def get_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


FFMPEG = get_ffmpeg()
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # sembunyikan jendela cmd


def run_ffmpeg(args, cwd=None):
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"] + args
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if p.returncode != 0:
        raise RuntimeError("FFmpeg gagal:\n" + p.stderr[-1500:])
    return p


def probe_video(path):
    """Ambil durasi, lebar, tinggi, ada audio atau tidak (tanpa ffprobe)."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    err = p.stderr
    dur = 0.0
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    w = h = 0
    for line in err.splitlines():
        if "Video:" in line:
            m2 = re.search(r",\s*(\d{2,5})x(\d{2,5})", line)
            if m2:
                w, h = int(m2.group(1)), int(m2.group(2))
                break
    rot = re.search(r"rotate\s*:\s*(-?\d+)", err) or re.search(r"rotation of (-?\d+)", err)
    if rot and abs(int(float(rot.group(1)))) in (90, 270):
        w, h = h, w
    has_audio = "Audio:" in err
    return dur, w, h, has_audio


# --------------------------------------------------------------------------
# Deteksi spesifikasi komputer
# --------------------------------------------------------------------------
def detect_hardware():
    info = {"gpu": False, "gpu_name": "", "vram_gb": 0.0, "ram_gb": 0.0,
            "cpu_threads": os.cpu_count() or 4, "nvenc": False}
    try:
        import psutil
        info["ram_gb"] = psutil.virtual_memory().total / 1024 ** 3
    except Exception:
        pass
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            info["gpu"] = True
    except Exception:
        pass
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run([smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=NO_WINDOW).stdout.strip().splitlines()
            if out:
                name, mem = out[0].rsplit(",", 1)
                info["gpu_name"] = name.strip()
                info["vram_gb"] = float(mem) / 1024
                info["nvenc"] = True
        except Exception:
            pass
    return info


def pick_whisper_setup(hw, override="Otomatis"):
    """Pilih model Whisper sesuai spek."""
    if hw["gpu"]:
        device, compute = "cuda", "float16"
        if hw["vram_gb"] >= 5 or hw["vram_gb"] == 0:
            model = "large-v3-turbo"
        elif hw["vram_gb"] >= 3:
            model = "medium"
        else:
            model = "small"
            compute = "int8_float16"
    else:
        device, compute = "cpu", "int8"
        if hw["ram_gb"] >= 16 and hw["cpu_threads"] >= 8:
            model = "small"
        elif hw["ram_gb"] >= 8:
            model = "base"
        else:
            model = "tiny"
    if override and override != "Otomatis":
        model = override
    return model, device, compute


HW = detect_hardware()


def hardware_summary():
    w_model, w_dev, _ = pick_whisper_setup(HW)
    gpu = f"{HW['gpu_name'] or 'NVIDIA'} ({HW['vram_gb']:.1f} GB VRAM) ✅" if HW["gpu"] else "Tidak ada GPU NVIDIA (pakai CPU)"
    llm = ollama_model() or "tidak aktif (pakai algoritma skor bawaan)"
    return (f"**Spek terdeteksi** — CPU: {HW['cpu_threads']} thread · RAM: {HW['ram_gb']:.1f} GB · GPU: {gpu}\n\n"
            f"**Setelan otomatis** — Whisper: `{w_model}` di `{w_dev}` · Encoder video: "
            f"`{'NVENC (GPU)' if HW['nvenc'] else 'x264 (CPU)'}` · AI highlight (Ollama): `{llm}`")


# --------------------------------------------------------------------------
# Download / input (dengan cache)
# --------------------------------------------------------------------------
def source_key(url=None, path=None):
    h = hashlib.sha1()
    if url:
        h.update(url.strip().encode())
    else:
        p = Path(path)
        h.update(str(p.stat().st_size).encode())
        with open(p, "rb") as f:
            h.update(f.read(2 * 1024 * 1024))
    return h.hexdigest()[:16]


def download_video(url, outdir, progress=None):
    import yt_dlp

    def hook(d):
        if progress and d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                progress(d.get("downloaded_bytes", 0) / tot, "Mengunduh video...")

    opts = {
        "outtmpl": str(Path(outdir) / "source.%(ext)s"),
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "ffmpeg_location": FFMPEG,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    files = sorted(glob.glob(str(Path(outdir) / "source.*")), key=os.path.getsize, reverse=True)
    files = [f for f in files if not f.endswith((".part", ".ytdl", ".json"))]
    if not files:
        raise RuntimeError("Download gagal: file video tidak ditemukan.")
    return files[0], info.get("title") or "video"


def get_source(url, upload, progress):
    """Kembalikan (path video, judul, folder cache). Video dari link yang sama tidak diunduh ulang."""
    if url:
        key = source_key(url=url)
        cdir = CACHE_DIR / key
        cdir.mkdir(exist_ok=True)
        meta = cdir / "meta.json"
        if meta.exists():
            m = json.loads(meta.read_text(encoding="utf-8"))
            if Path(m["video"]).exists():
                return m["video"], m["title"], cdir
        video, title = download_video(url, cdir, progress)
        meta.write_text(json.dumps({"video": video, "title": title}), encoding="utf-8")
        return video, title, cdir
    src = Path(upload)
    key = source_key(path=src)
    cdir = CACHE_DIR / key
    cdir.mkdir(exist_ok=True)
    video = cdir / ("source" + src.suffix.lower())
    if not video.exists():
        shutil.copy(src, video)
    return str(video), src.stem, cdir


# --------------------------------------------------------------------------
# Transkripsi (dengan cache)
# --------------------------------------------------------------------------
_MODEL_CACHE = {}


def load_whisper(model, device, compute):
    from faster_whisper import WhisperModel
    key = (model, device, compute)
    if key not in _MODEL_CACHE:
        _MODEL_CACHE.clear()
        _MODEL_CACHE[key] = WhisperModel(model, device=device, compute_type=compute,
                                         cpu_threads=max(1, (os.cpu_count() or 4)))
    return _MODEL_CACHE[key]


def transcribe(video, language, override, progress=None):
    model_name, device, compute = pick_whisper_setup(HW, override)
    lang = None if language == "Otomatis" else language

    def _run(mname, dev, comp):
        model = load_whisper(mname, dev, comp)
        segs, info = model.transcribe(str(video), language=lang, word_timestamps=True,
                                      vad_filter=True, beam_size=5 if dev == "cuda" else 1)
        out = []
        for s in segs:
            words = [{"w": w.word, "s": w.start, "e": w.end} for w in (s.words or [])]
            out.append({"start": s.start, "end": s.end, "text": s.text.strip(), "words": words})
            if progress and info.duration:
                progress(min(1.0, s.end / info.duration),
                         f"Transkripsi ({mname}, {dev})... {int(s.end)}/{int(info.duration)} detik")
        return out, info.language

    try:
        return _run(model_name, device, compute)
    except Exception as e:
        if device == "cuda":  # GPU gagal (mis. DLL CUDA tidak ada) -> fallback CPU
            print("GPU gagal, pindah ke CPU:", e)
            HW["gpu"] = False
            _MODEL_CACHE.clear()
            m2, d2, c2 = pick_whisper_setup(HW, override)
            return _run(m2, d2, c2)
        raise


def get_transcript(video, cdir, language, override, progress):
    model_name = pick_whisper_setup(HW, override)[0]
    cfile = Path(cdir) / f"transcript_{model_name}_{language}.json"
    if cfile.exists():
        d = json.loads(cfile.read_text(encoding="utf-8"))
        return d["segments"], d["language"], True
    segs, lang = transcribe(video, language, override, progress)
    cfile.write_text(json.dumps({"segments": segs, "language": lang}, ensure_ascii=False), encoding="utf-8")
    return segs, lang, False


# --------------------------------------------------------------------------
# Pemilihan highlight
# --------------------------------------------------------------------------
HOOK_WORDS = [
    # Indonesia
    "rahasia", "penting", "ternyata", "kenapa", "bagaimana", "gimana", "jangan", "harus", "cara",
    "tips", "trik", "kesalahan", "salah", "gila", "parah", "serius", "jujur", "pertama", "terbaik",
    "terburuk", "uang", "juta", "miliar", "sukses", "gagal", "bahaya", "wow", "astaga", "anjir",
    "sebenarnya", "faktanya", "intinya", "kuncinya", "masalahnya", "bayangkan", "percaya",
    # English
    "secret", "important", "why", "how", "never", "always", "mistake", "best", "worst", "money",
    "million", "crazy", "insane", "truth", "actually", "imagine", "key", "problem", "story",
]

STOPWORDS = set("""yang dan di ke dari ini itu untuk dengan ada tidak saya kita kami kalian kamu dia mereka
akan sudah bisa juga atau karena jadi kalau pada dalam adalah seperti lebih sangat banyak sekali
oke baik terus lagi saja aja nya ya kan sih dong deh nah tapi namun agar supaya bahwa hanya masih
the and to of a in is it that for on with as this be are was you i we they he she at by an or
have has not but so if just do what all can will your our my me from about there their""".split())


def audio_energy(video):
    """RMS energi audio per detik (untuk mendeteksi momen 'ramai')."""
    import numpy as np
    try:
        from faster_whisper.audio import decode_audio
        a = decode_audio(str(video), sampling_rate=8000)
        n = int(len(a) / 8000)
        if n <= 0:
            return None
        a = a[: n * 8000].reshape(n, 8000)
        rms = np.sqrt((a.astype("float32") ** 2).mean(axis=1) + 1e-9)
        return (rms - rms.mean()) / (rms.std() + 1e-9)
    except Exception:
        return None


def candidate_windows(segments, min_len, max_len):
    """Kandidat klip yang selalu mulai & berakhir di batas kalimat."""
    cands = []
    n = len(segments)
    for i in range(n):
        start = segments[i]["start"]
        for j in range(i, n):
            L = segments[j]["end"] - start
            if L > max_len:
                break
            if L >= min_len:
                cands.append((i, j))
    return cands


def score_window(segments, i, j, energy):
    text = " ".join(s["text"] for s in segments[i:j + 1])
    low = text.lower()
    start, end = segments[i]["start"], segments[j]["end"]
    L = max(1e-3, end - start)
    words = sum(len(s["words"]) or len(s["text"].split()) for s in segments[i:j + 1])
    density = words / L
    hooks = sum(low.count(h) for h in HOOK_WORDS)
    punct = text.count("?") + text.count("!")
    nums = len(re.findall(r"\d", text))
    first = segments[i]["text"].lower()
    hook_open = 1.0 if (first.endswith("?") or any(first.startswith(h) for h in HOOK_WORDS)) else 0.0
    ends_clean = 1.0 if segments[j]["text"].rstrip().endswith((".", "!", "?")) else 0.0
    en = 0.0
    if energy is not None and len(energy):
        a, b = int(start), max(int(start) + 1, int(end))
        en = float(energy[a:b].mean()) if a < len(energy) else 0.0
    gaps = sum(max(0, segments[k + 1]["start"] - segments[k]["end"]) for k in range(i, j))
    return (1.2 * min(density, 4.0) + 0.6 * hooks / (L / 30) + 0.5 * punct / (L / 30)
            + 0.1 * min(nums, 10) + 1.0 * hook_open + 0.5 * ends_clean + 0.8 * en - 0.15 * gaps)


def heuristic_highlights(segments, n_clips, min_len, max_len, energy):
    cands = candidate_windows(segments, min_len, max_len)
    if not cands:
        if not segments:
            return []
        s0 = segments[0]["start"]
        return [{"start": s0, "end": min(segments[-1]["end"], s0 + max_len),
                 "title": make_title(segments[0]["text"]), "score": 50}]
    scored = sorted(((score_window(segments, i, j, energy), i, j) for i, j in cands), reverse=True)
    hi, lo = scored[0][0], scored[-1][0]
    chosen = []
    for sc, i, j in scored:
        s, e = segments[i]["start"], segments[j]["end"]
        if all(e <= c["start"] or s >= c["end"] for c in chosen):
            txt = " ".join(x["text"] for x in segments[i:j + 1])
            pct = 100 if hi == lo else int(40 + 59 * (sc - lo) / (hi - lo))
            chosen.append({"start": s, "end": e, "title": make_title(txt), "score": pct})
        if len(chosen) >= n_clips:
            break
    return chosen


def make_title(text, n=8):
    words = re.sub(r"\s+", " ", text).strip().split(" ")
    t = " ".join(words[:n]).rstrip(",.;:")
    return (t + "...") if len(words) > n else t


def ollama_model():
    """Nama model Ollama yang terpasang, kalau Ollama sedang berjalan."""
    try:
        import requests
        r = requests.get("http://127.0.0.1:11434/api/tags", timeout=1.5)
        models = [m["name"] for m in r.json().get("models", [])]
        if not models:
            return None
        pref = ["qwen3", "qwen2.5", "llama3.1", "llama3.2", "gemma3", "gemma", "mistral", "phi"]
        for p in pref:
            for m in models:
                if m.startswith(p) and "embed" not in m and "coder" not in m:
                    return m
        return next((m for m in models if "embed" not in m), None)
    except Exception:
        return None


def _ollama_json(model, prompt):
    import requests
    r = requests.post("http://127.0.0.1:11434/api/generate", timeout=900, json={
        "model": model, "prompt": prompt, "stream": False, "format": "json", "think": False,
        "options": {"temperature": 0.3, "num_ctx": 16384}})
    r.raise_for_status()
    return json.loads(r.json()["response"])


def llm_highlights(segments, n_clips, min_len, max_len, model, progress=None):
    """AI lokal memilih momen. Video panjang dipecah per bagian supaya muat di konteks model."""
    lines = [f"[{i}] ({s['start']:.0f}-{s['end']:.0f}s) {s['text']}" for i, s in enumerate(segments)]
    chunks, cur, size = [], [], 0
    for ln in lines:
        if size + len(ln) > 14000 and cur:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append(cur)
    per_chunk = max(1, math.ceil(n_clips / len(chunks)) + (1 if len(chunks) > 1 else 0))

    found = []
    for ci, ch in enumerate(chunks):
        if progress:
            progress(ci / len(chunks), f"AI ({model}) membaca bagian {ci + 1}/{len(chunks)}...")
        prompt = (
            "Kamu editor video pendek (TikTok/Reels/Shorts) yang ahli mencari momen viral.\n"
            f"Dari transkrip bernomor di bawah, pilih maksimal {per_chunk} klip terbaik. Setiap klip adalah "
            f"rentang kalimat berurutan dari nomor 'from' sampai 'to', durasi total {min_len}-{max_len} detik, "
            "punya hook kuat di 3 detik pertama, bisa dipahami tanpa konteks, punya akhir yang tuntas, "
            "dan tidak saling tumpang tindih.\n"
            "Untuk setiap klip berikan: title (judul hook maks 8 kata, bikin penasaran), "
            "caption (1-2 kalimat untuk deskripsi postingan), hashtags (5 hashtag relevan), "
            "score (1-100 potensi viral).\n"
            "Gunakan bahasa yang sama dengan transkrip. Jawab HANYA JSON:\n"
            '{"clips":[{"from":0,"to":5,"title":"...","caption":"...","hashtags":["#a","#b"],"score":85}]}\n\n'
            "TRANSKRIP:\n" + "\n".join(ch))
        try:
            data = _ollama_json(model, prompt)
        except Exception as e:
            print("Ollama gagal di bagian", ci + 1, e)
            continue
        for c in data.get("clips", []) if isinstance(data, dict) else []:
            try:
                a, b = int(c["from"]), int(c["to"])
            except Exception:
                continue
            a, b = max(0, min(a, b)), min(len(segments) - 1, max(a, b))
            s, e = segments[a]["start"], segments[b]["end"]
            while e - s < min_len and b < len(segments) - 1:
                b += 1
                e = segments[b]["end"]
            while e - s > max_len and b > a:
                b -= 1
                e = segments[b]["end"]
            if e - s < min_len * 0.6:
                continue
            tags = c.get("hashtags") or []
            if isinstance(tags, str):
                tags = tags.split()
            tags = ["#" + str(t).lstrip("#").replace(" ", "") for t in tags if str(t).strip()][:8]
            try:
                score = int(float(c.get("score", 70)))
            except Exception:
                score = 70
            found.append({"start": s, "end": e,
                          "title": str(c.get("title") or make_title(segments[a]["text"]))[:90],
                          "caption": str(c.get("caption") or "")[:400], "hashtags": tags,
                          "score": max(1, min(100, score))})
    found.sort(key=lambda c: c["score"], reverse=True)
    clips = []
    for c in found:
        if all(c["end"] <= x["start"] or c["start"] >= x["end"] for x in clips):
            clips.append(c)
        if len(clips) >= n_clips:
            break
    return clips


def parse_time(t):
    t = t.strip().replace(",", ".")
    parts = [float(p) for p in t.split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


def parse_manual_ranges(text, duration):
    ranges = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^([\d:.,]+)\s*(?:-|–|sampai|to)\s*([\d:.,]+)\s*(.*)$", line)
        if not m:
            raise ValueError(f"Format rentang tidak dikenali: '{line}'. Contoh: 1:20-2:05")
        s, e = parse_time(m.group(1)), parse_time(m.group(2))
        if e <= s:
            raise ValueError(f"Waktu selesai harus setelah waktu mulai: '{line}'")
        ranges.append((s, min(e, duration or e), m.group(3).strip()))
    return ranges


def text_between(segments, s, e):
    return " ".join(x["text"] for x in segments if x["end"] > s and x["start"] < e)


def auto_hashtags(text, k=4):
    words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]{5,}", text)]
    common = [w for w, _ in Counter(w for w in words if w not in STOPWORDS).most_common(k)]
    return ["#" + w for w in common] + ["#fyp", "#viral", "#shorts"]


# --------------------------------------------------------------------------
# Crop pintar: tracking wajah dinamis
# --------------------------------------------------------------------------
_FACE = None


def face_track(video, start, end, src_w, src_h, crop_w):
    """Lacak wajah sepanjang klip. Kembalikan ekspresi FFmpeg untuk posisi x crop
    (kamera bergeser halus saat pembicara pindah), atau None kalau tidak ada wajah."""
    global _FACE
    import cv2
    import numpy as np
    if _FACE is None:
        _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        if _FACE.empty():
            raise RuntimeError("model deteksi wajah tidak ditemukan")
    cap = cv2.VideoCapture(str(video))
    step = 0.5
    times, xs = [], []
    t = start
    while t < end:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if ok:
            scale = 480 / frame.shape[1]
            small = cv2.resize(frame, (480, int(frame.shape[0] * scale)))
            gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
            faces = _FACE.detectMultiScale(gray, 1.1, 5, minSize=(28, 28))
            if len(faces):
                x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
                times.append(t - start)
                xs.append((x + w / 2) / scale)
        t += step
    cap.release()
    if len(xs) < 2:
        return None

    # isi bagian tanpa wajah dengan posisi terdekat, lalu haluskan (median 5 titik)
    grid = np.arange(0, end - start + 1e-6, step)
    filled = np.interp(grid, times, xs)
    sm = np.array([np.median(filled[max(0, k - 2):k + 3]) for k in range(len(filled))])

    lo, hi = 0, src_w - crop_w
    to_x = lambda cx: float(min(max(lo, cx - crop_w / 2), hi))

    # "kamera" hanya bergeser kalau wajah keluar zona aman (hindari goyang)
    dead = 0.12 * crop_w
    cur = to_x(sm[0])
    changes = []  # (waktu, dari, ke)
    for k in range(1, len(sm)):
        target = to_x(sm[k])
        if abs(target - cur) > dead:
            changes.append((float(grid[k]), cur, target))
            cur = target
    if not changes:
        return f"{to_x(sm[0]):.1f}"
    # gabungkan perpindahan yang terlalu rapat (< 1,5 detik)
    merged = [changes[0]]
    for c in changes[1:]:
        if c[0] - merged[-1][0] < 1.5:
            merged[-1] = (merged[-1][0], merged[-1][1], c[2])
        else:
            merged.append(c)
    merged = merged[-40:]
    pan = 0.5  # detik transisi
    expr = f"{merged[-1][2]:.1f}"
    for tc, a, b in reversed(merged):
        ramp = f"{a:.1f}+({b - a:.1f})*(t-{tc:.2f})/{pan}"
        expr = f"if(lt(t,{tc:.2f}),{a:.1f},if(lt(t,{tc + pan:.2f}),{ramp},{expr}))"
    # nilai sebelum perpindahan pertama
    return expr


# --------------------------------------------------------------------------
# Hapus jeda / jump cut
# --------------------------------------------------------------------------
def keep_intervals(segments, s, e, max_gap=0.45, pad=0.12):
    """Bagian klip yang dipertahankan (waktu relatif klip), jeda hening > max_gap dibuang."""
    words = [w for seg in segments for w in seg["words"] if w["e"] > s and w["s"] < e]
    if len(words) < 2:
        return [(0.0, e - s)]
    out = []
    cur_s = 0.0
    for a, b in zip(words, words[1:]):
        gap = b["s"] - a["e"]
        if gap > max_gap:
            out.append((cur_s, min(e - s, a["e"] - s + pad)))
            cur_s = max(0.0, b["s"] - s - pad)
    out.append((cur_s, e - s))
    merged = []
    for a, b in out:
        if b - a < 0.08:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged or [(0.0, e - s)]


def make_time_mapper(intervals):
    """Ubah waktu asli (relatif klip) ke waktu setelah jeda dibuang."""
    def f(t):
        acc = 0.0
        for a, b in intervals:
            if t < a:
                return acc
            if t <= b:
                return acc + (t - a)
            acc += b - a
        return acc
    return f


# --------------------------------------------------------------------------
# Subtitle & judul hook (ASS)
# --------------------------------------------------------------------------
SUB_STYLES = {
    "Kuning (TikTok)": ("&H00FFFFFF", "&H0000E5FF"),
    "Hijau neon": ("&H00FFFFFF", "&H0014FF39"),
    "Merah muda": ("&H00FFFFFF", "&H00B469FF"),
    "Biru muda": ("&H00FFFFFF", "&H00FFD000"),
    "Putih polos": ("&H00FFFFFF", "&H00FFFFFF"),
}
SUB_SIZES = {"Kecil": 62, "Sedang": 78, "Besar": 96}


def ass_time(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def clean_text(w):
    return w.strip().replace("{", "").replace("}", "").replace("\\", "")


def build_ass(segments, start, end, out_path, mapper=None, subtitles=True, style="Kuning (TikTok)",
              size="Sedang", position="Bawah", hook_title=None, words_per_chunk=3, total_len=None):
    mp = mapper or (lambda t: t)
    primary, hl = SUB_STYLES.get(style, SUB_STYLES["Kuning (TikTok)"])
    fs = SUB_SIZES.get(size, 78)
    align, margin_v = {"Bawah": (2, 520), "Tengah": (5, 0), "Atas": (8, 380)}.get(position, (2, 520))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Black,{fs},{primary},&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{max(4, fs // 13)},2,{align},60,60,{margin_v},1
Style: Hook,Arial Black,64,&H00000000,&H000000FF,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,18,0,8,90,90,170,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if hook_title:
        dur = min(4.0, total_len or 4.0)
        lines.append(f"Dialogue: 1,{ass_time(0)},{ass_time(dur)},Hook,,0,0,0,,"
                     f"{{\\fad(150,250)}}{clean_text(hook_title).rstrip('.').rstrip(',')}")
    if subtitles:
        words = []
        for s in segments:
            if s["end"] < start or s["start"] > end:
                continue
            if s["words"]:
                words += [w for w in s["words"] if w["e"] > start and w["s"] < end]
            else:
                toks = s["text"].split()
                d = (s["end"] - s["start"]) / max(1, len(toks))
                words += [{"w": " " + t, "s": s["start"] + k * d, "e": s["start"] + (k + 1) * d}
                          for k, t in enumerate(toks)]
        T = lambda t: mp(min(max(t, start), end) - start)
        for c in range(0, len(words), words_per_chunk):
            chunk = words[c:c + words_per_chunk]
            ce = T(chunk[-1]["e"])
            if c + words_per_chunk < len(words):
                ce = max(ce, T(words[c + words_per_chunk]["s"]))
            for k, w in enumerate(chunk):
                ws = T(w["s"])
                we = T(chunk[k + 1]["s"]) if k + 1 < len(chunk) else ce
                if we - ws < 0.02:
                    continue
                parts = []
                for m, w2 in enumerate(chunk):
                    txt = clean_text(w2["w"]).upper()
                    parts.append(f"{{\\c{hl}&}}{txt}{{\\c{primary}&}}" if m == k else txt)
                lines.append(f"Dialogue: 0,{ass_time(ws)},{ass_time(we)},Default,,0,0,0,,{' '.join(parts)}")
    Path(out_path).write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# Render klip
# --------------------------------------------------------------------------
def render_clip(video, src_w, src_h, has_audio, clip, out_path, mode, ass_path, use_nvenc,
                intervals=None, facecam=None):
    W, H = 1080, 1920
    s, e = clip["start"], clip["end"]
    dur = e - s
    if mode.startswith("Facecam") and not facecam:
        mode = "Gameplay kotak tengah + blur"  # facecam tidak ditemukan
    if mode.startswith("Facecam") and facecam and src_w:
        fx, fy, fw, fh = facecam
        gw = min(src_w, int(src_h * 1080 / 1280)) // 2 * 2
        gx = (src_w - gw) // 2
        pre = (f"split=2[fa][fb];[fa]crop={fw}:{fh}:{fx}:{fy},scale=1080:640,setsar=1[top];"
               f"[fb]crop={gw}:{src_h // 2 * 2}:{gx}:0,scale=1080:1280,setsar=1[bot];"
               f"[top][bot]vstack=2,setsar=1")
    elif mode == "Gameplay kotak tengah + blur" and src_w:
        bw = min(src_w, int(src_h * 1.2)) // 2 * 2
        bx = (src_w - bw) // 2
        pre = (f"split=2[a0][b0];[a0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
               f"scale=270:480,boxblur=10:2,scale={W}:{H},eq=brightness=-0.12[bg];"
               f"[b0]crop={bw}:{src_h // 2 * 2}:{bx}:0,scale={W}:-2[fg];"
               f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    elif mode == "Blur background (video utuh)" or src_w == 0:
        pre = (f"split=2[a0][b0];[a0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
               f"scale=270:480,boxblur=10:2,scale={W}:{H}[bg];"
               f"[b0]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
               f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    elif mode == "Asli (tanpa crop)":
        pre = "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1"
    else:
        target_ratio = W / H
        if src_w / src_h > target_ratio:
            cw, ch = int(src_h * target_ratio) // 2 * 2, src_h // 2 * 2
            xexpr = f"{(src_w - cw) / 2:.1f}"
            if mode.startswith("Ikuti wajah"):
                try:
                    fx = face_track(video, s, e, src_w, src_h, cw)
                    if fx:
                        xexpr = fx
                except Exception as ex:
                    print("Deteksi wajah gagal, pakai tengah:", ex)
            pre = f"crop=w={cw}:h={ch}:x='{xexpr}':y=0,scale={W}:{H},setsar=1"
        else:
            pre = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"

    graph = f"[0:v]{pre}[vp]"
    vlabel, alabel = "[vp]", "0:a?" if has_audio else None
    if intervals and len(intervals) > 1:
        k = len(intervals)
        graph += f";[vp]split={k}" + "".join(f"[vs{i}]" for i in range(k))
        if has_audio:
            graph += f";[0:a]asplit={k}" + "".join(f"[as{i}]" for i in range(k))
        cat = ""
        for i, (a, b) in enumerate(intervals):
            graph += f";[vs{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[vt{i}]"
            if has_audio:
                graph += f";[as{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[at{i}]"
                cat += f"[vt{i}][at{i}]"
            else:
                cat += f"[vt{i}]"
        graph += f";{cat}concat=n={k}:v=1:a={1 if has_audio else 0}[vc]" + ("[ac]" if has_audio else "")
        vlabel = "[vc]"
        alabel = "[ac]" if has_audio else None
    if ass_path:
        graph += f";{vlabel}ass={Path(ass_path).name}[v]"
    else:
        graph += f";{vlabel}null[v]"

    def enc_args(nv):
        if nv:
            return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21", "-b:v", "0"]
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]

    base = ["-ss", f"{s:.3f}", "-t", f"{dur:.3f}", "-i", str(video),
            "-filter_complex", graph, "-map", "[v]"]
    if alabel:
        base += ["-map", alabel, "-c:a", "aac", "-b:a", "160k"]
    base += ["-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    cwd = str(Path(out_path).parent)
    try:
        run_ffmpeg(base + enc_args(use_nvenc) + [Path(out_path).name], cwd=cwd)
    except RuntimeError:
        if not use_nvenc:
            raise
        run_ffmpeg(base + enc_args(False) + [Path(out_path).name], cwd=cwd)


def safe_name(t, n=50):
    t = re.sub(r"[^\w\s-]", "", t, flags=re.UNICODE).strip()
    return re.sub(r"\s+", "_", t)[:n] or "klip"


# --------------------------------------------------------------------------
# Pipeline utama
# --------------------------------------------------------------------------
class Prog:
    """Pembagi progress untuk banyak video sekaligus."""

    def __init__(self, cb, i=0, n=1):
        self.cb, self.i, self.n = cb, i, n

    def sub(self, a, b):
        def f(v, desc=""):
            if self.cb:
                self.cb((self.i + a + (b - a) * max(0.0, min(1.0, v))) / self.n,
                        desc=(f"[Video {self.i + 1}/{self.n}] " if self.n > 1 else "") + desc)
        return f


def process_one(url, upload, opts, prog, job_root):
    log = []
    video, title, cdir = get_source(url, upload, prog.sub(0.0, 0.12))
    duration, w, h, has_audio = probe_video(video)
    log.append(f"🎬 **{title}** — {duration / 60:.1f} menit, {w}x{h}")
    job = job_root / safe_name(title, 40)
    job.mkdir(parents=True, exist_ok=True)

    is_game = opts.get("content", "").startswith("Game")
    n = int(opts["n_clips"])
    mn, mx = sorted((opts["min_len"], opts["max_len"]))
    segments = []
    if not is_game or (opts.get("game_voice") and has_audio):
        p = prog.sub(0.12, 0.45 if is_game else 0.6)
        p(0, "Memuat model transkripsi (unduh otomatis saat pertama kali)...")
        segments, lang, cached = get_transcript(video, cdir, opts["language"], opts["whisper"], p)
        if not segments and not is_game:
            raise RuntimeError("Tidak ada ucapan yang terdeteksi di video ini. "
                               "Kalau ini video game, pilih Jenis video: Game.")
        log.append(f"Bahasa: {lang} · {len(segments)} kalimat" + (" · transkrip dari cache ⚡" if cached else ""))
        (job / "transkrip.txt").write_text(
            "\n".join(f"[{ass_time(s['start'])}] {s['text']}" for s in segments), encoding="utf-8")

    clips = []
    facecam = None
    manual = parse_manual_ranges(opts["manual"], duration)
    if is_game:
        import game_mode
        p = prog.sub(0.45 if segments else 0.12, 0.7)
        rms, flux, motion = game_mode.get_features(FFMPEG, video, duration, cdir, NO_WINDOW, has_audio, p)
        if opts["crop"].startswith("Facecam"):
            try:
                global _FACE
                import cv2
                if _FACE is None:
                    _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
                facecam = game_mode.facecam_box(video, w, h, duration, _FACE)
            except Exception as ex:
                print("Deteksi facecam gagal:", ex)
            log.append("📷 Facecam terdeteksi." if facecam else
                       "📷 Facecam tidak ditemukan — pakai layout gameplay kotak tengah.")
        if manual:
            for s, e, t in manual:
                clips.append({"start": s, "end": e, "title": t or "MOMEN EPIC", "score": "-",
                              "hashtags": game_mode.GAME_TAGS.get(opts["game"], game_mode.GAME_TAGS["Lainnya"])})
            log.append(f"Memakai {len(clips)} rentang manual.")
        else:
            clips = game_mode.game_highlights(rms, flux, motion, segments, n, mn, mx, duration, opts["game"])
            log.append("🎮 Highlight game dipilih dari suara aksi, gerakan layar"
                       + (" & suara announcer/streamer." if segments else "."))
    elif manual:
        for s, e, t in manual:
            txt = text_between(segments, s, e)
            clips.append({"start": s, "end": e, "title": t or make_title(txt), "score": "-"})
        log.append(f"Memakai {len(clips)} rentang manual.")
    else:
        llm = ollama_model() if opts["ai_mode"] != "Algoritma bawaan" else None
        if opts["ai_mode"] == "AI lokal (Ollama)" and not llm:
            log.append("⚠️ Ollama tidak berjalan / belum ada model — pakai algoritma bawaan.")
        if llm:
            try:
                clips = llm_highlights(segments, n, mn, mx, llm, p)
                log.append(f"🤖 Highlight dipilih oleh AI lokal: {llm}")
            except Exception as e:
                log.append(f"⚠️ Ollama gagal ({e}); pakai algoritma bawaan.")
        if len(clips) < n:
            p(0.9, "Menilai momen dengan algoritma...")
            extra = heuristic_highlights(segments, n, mn, mx, audio_energy(video))
            for c in extra:
                if len(clips) >= n:
                    break
                if all(c["end"] <= x["start"] or c["start"] >= x["end"] for x in clips):
                    clips.append(c)
            if not llm:
                log.append("Highlight dipilih oleh algoritma skor (hook, kepadatan bicara, energi suara).")
    clips.sort(key=lambda c: c["start"])

    outputs, gallery, rows, captions = [], [], [], []
    p = prog.sub(0.7, 1.0)
    for k, c in enumerate(clips, 1):
        p((k - 1) / max(1, len(clips)), f"Render klip {k}/{len(clips)}...")
        txt = text_between(segments, c["start"], c["end"])
        if not c.get("hashtags"):
            c["hashtags"] = auto_hashtags(txt)
        if not c.get("caption"):
            words = txt.split()
            c["caption"] = " ".join(words[:28]) + ("..." if len(words) > 28 else "")
        name = f"{k:02d}_{safe_name(c['title'])}"
        intervals = (keep_intervals(segments, c["start"], c["end"])
                     if opts["remove_silence"] and not is_game else None)
        mapper = make_time_mapper(intervals) if intervals else None
        final_len = sum(b - a for a, b in intervals) if intervals else c["end"] - c["start"]
        ass = None
        if (opts["subtitles"] and segments) or opts["hook_title"]:
            ass = job / f"{name}.ass"
            build_ass(segments, c["start"], c["end"], ass, mapper, opts["subtitles"] and bool(segments),
                      opts["sub_style"],
                      opts["sub_size"], opts["sub_pos"], c["title"] if opts["hook_title"] else None,
                      total_len=final_len)
        out = job / f"{name}.mp4"
        render_clip(video, w, h, has_audio, c, out, opts["crop"], ass, HW["nvenc"], intervals, facecam)
        if ass:
            try:
                ass.unlink()
            except Exception:
                pass
        cap_text = f"{c['title']}\n\n{c['caption']}\n\n{' '.join(c['hashtags'])}\n"
        (job / f"{name}.txt").write_text(cap_text, encoding="utf-8")
        captions.append(f"=== {k}. {c['title']} ===\n{cap_text}")
        outputs.append(str(out))
        gallery.append((str(out), f"{k}. {c['title']}"))
        saved = (c["end"] - c["start"]) - final_len
        rows.append([title[:30], k, c["title"], ass_time(c["start"])[:-3], f"{final_len:.0f} dtk"
                     + (f" (-{saved:.0f})" if saved >= 1 else ""), c["score"], " ".join(c["hashtags"][:4])])
    (job / "semua_caption.txt").write_text("\n".join(captions), encoding="utf-8")
    log.append(f"✅ {len(outputs)} klip → `{job}`")
    return gallery, rows, outputs, log, job


def process(urls_text, upload, opts, progress=None):
    urls = [u.strip() for u in (urls_text or "").splitlines() if u.strip()]
    sources = [(u, None) for u in urls]
    if upload:
        ups = upload if isinstance(upload, list) else [upload]
        sources += [(None, u if isinstance(u, str) else u.name) for u in ups]
    if not sources:
        raise ValueError("Masukkan link atau upload video terlebih dahulu.")
    if opts["manual"].strip() and len(sources) > 1:
        raise ValueError("Rentang manual hanya bisa dipakai untuk 1 video.")

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    job_root = WORK_DIR / stamp
    job_root.mkdir(parents=True, exist_ok=True)
    gallery, rows, outputs, logs = [], [], [], []
    for i, (u, f) in enumerate(sources):
        prog = Prog(progress, i, len(sources))
        try:
            g, r, o, l, job = process_one(u, f, opts, prog, job_root)
            gallery += g
            rows += r
            outputs += o
            logs += l
        except Exception as e:
            if len(sources) == 1:
                raise
            logs.append(f"❌ Gagal memproses {u or Path(f).name}: {str(e)[:300]}")

    zpath = job_root / f"semua_klip_{stamp}.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for fpath in job_root.rglob("*"):
            if fpath.is_file() and fpath != zpath:
                z.write(fpath, fpath.relative_to(job_root))
    if progress:
        progress(1.0, desc="Selesai!")
    logs.append(f"📁 Semua hasil: `{job_root}`")
    return gallery, rows, outputs + [str(zpath)], "\n\n".join(logs)


def open_folder():
    try:
        if os.name == "nt":
            os.startfile(str(WORK_DIR))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(WORK_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(WORK_DIR)])
    except Exception:
        pass


# --------------------------------------------------------------------------
# Tampilan (Gradio)
# --------------------------------------------------------------------------
GAME_LIST = ["Mobile Legends", "PUBG Mobile", "Free Fire", "GTA V", "Valorant", "Genshin Impact", "Lainnya"]


def build_ui():
    import gradio as gr

    def run(urls, upload, content, game, gvoice, n, mn, mx, lang, crop, subs, style, size, pos, hook, silence,
            ai, wm, manual, progress=gr.Progress()):
        opts = dict(content=content, game=game, game_voice=gvoice, n_clips=n, min_len=mn, max_len=mx,
                    language=lang, crop=crop, subtitles=subs,
                    sub_style=style, sub_size=size, sub_pos=pos, hook_title=hook, remove_silence=silence,
                    ai_mode=ai, whisper=wm, manual=manual or "")
        try:
            return process(urls, upload, opts, progress)
        except Exception as e:
            raise gr.Error(str(e)[:600])

    vf = APP_DIR / ".version"
    ver = vf.read_text().strip()[:7] if vf.exists() else "lokal"
    import inspect
    theme = gr.themes.Soft()
    in_launch = "theme" in inspect.signature(gr.Blocks.launch).parameters
    blocks_kw = {} if in_launch else {"theme": theme}
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        demo = gr.Blocks(title="AutoClipper PRO", **blocks_kw)
    with demo:
        gr.Markdown("# ✂️ AutoClipper PRO\nTempel link atau upload video → otomatis jadi klip pendek 9:16 "
                    "dengan subtitle, judul hook, caption & hashtag. Gratis & berjalan di komputer Anda sendiri.")
        gr.Markdown(hardware_summary() + f" · Versi: `{ver}`")
        with gr.Row():
            with gr.Column(scale=1):
                urls = gr.Textbox(label="Link video (boleh banyak, satu per baris)", lines=3,
                                  placeholder="https://www.youtube.com/watch?v=...\nhttps://www.tiktok.com/...")
                upload = gr.File(label="...atau upload file video (boleh banyak)", file_types=["video"],
                                 type="filepath", file_count="multiple")
                content = gr.Radio(["Podcast / bicara", "Game (ML, PUBG, GTA, FF, dll.)"],
                                   value="Podcast / bicara", label="Jenis video")
                with gr.Group(visible=False) as game_box:
                    game = gr.Dropdown(list(GAME_LIST), value="Mobile Legends", label="Game",
                                       allow_custom_value=True)
                    gvoice = gr.Checkbox(value=True, label="Deteksi suara announcer/streamer "
                                         "(Savage, Maniac, Winner Winner, teriakan) + subtitle")
                n = gr.Slider(1, 20, value=5, step=1, label="Jumlah klip per video")
                with gr.Row():
                    mn = gr.Slider(10, 120, value=25, step=5, label="Durasi min (detik)")
                    mx = gr.Slider(15, 180, value=60, step=5, label="Durasi maks (detik)")
                crop = gr.Radio(["Ikuti wajah (9:16)", "Tengah (9:16)", "Blur background (video utuh)",
                                 "Gameplay kotak tengah + blur", "Facecam + gameplay (streamer)",
                                 "Asli (tanpa crop)"], value="Ikuti wajah (9:16)", label="Format video")
                with gr.Row():
                    hook = gr.Checkbox(value=True, label="Judul hook di 4 detik awal")
                    silence = gr.Checkbox(value=True, label="Hapus jeda hening (jump cut)")
                with gr.Accordion("🎨 Subtitle", open=False):
                    subs = gr.Checkbox(value=True, label="Subtitle otomatis kata per kata")
                    style = gr.Dropdown(list(SUB_STYLES), value="Kuning (TikTok)", label="Warna sorotan")
                    with gr.Row():
                        size = gr.Radio(list(SUB_SIZES), value="Sedang", label="Ukuran")
                        pos = gr.Radio(["Bawah", "Tengah", "Atas"], value="Bawah", label="Posisi")
                with gr.Accordion("⚙️ Pengaturan lanjutan", open=False):
                    lang = gr.Dropdown(["Otomatis", "id", "en", "ms", "jv", "su", "ja", "ko", "ar", "zh", "es"],
                                       value="Otomatis", label="Bahasa video")
                    ai = gr.Radio(["Otomatis", "AI lokal (Ollama)", "Algoritma bawaan"], value="Otomatis",
                                  label="Pemilih highlight")
                    wm = gr.Dropdown(["Otomatis", "tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"],
                                     value="Otomatis", label="Model Whisper (makin besar makin akurat tapi lambat)")
                    manual = gr.Textbox(label="Rentang manual (opsional, 1 video saja)", lines=3,
                                        placeholder="1:20-2:05 Judul klip pertama\n10:00-10:45")
                btn = gr.Button("🚀 Buat Klip", variant="primary", size="lg")
                folder_btn = gr.Button("📂 Buka folder hasil")
            with gr.Column(scale=2):
                gallery = gr.Gallery(label="Hasil klip", columns=3, height=560, object_fit="contain")
                table = gr.Dataframe(headers=["Video", "#", "Judul", "Mulai", "Durasi", "Skor viral", "Hashtag"],
                                     label="Daftar klip", interactive=False, wrap=True)
                files = gr.File(label="Unduh (klip + caption .txt + ZIP semuanya)", file_count="multiple")
                status = gr.Markdown()
        def on_content(c):
            g = c.startswith("Game")
            return (gr.update(visible=g),
                    gr.update(value="Gameplay kotak tengah + blur" if g else "Ikuti wajah (9:16)"),
                    gr.update(value=not g, interactive=not g),
                    gr.update(value=15 if g else 25), gr.update(value=45 if g else 60))

        content.change(on_content, content, [game_box, crop, silence, mn, mx])
        btn.click(run, [urls, upload, content, game, gvoice, n, mn, mx, lang, crop, subs, style, size, pos, hook,
                        silence, ai, wm, manual],
                  [gallery, table, files, status])
        folder_btn.click(open_folder, None, None)
    demo._ac_theme = theme if in_launch else None
    return demo


if __name__ == "__main__":
    print(hardware_summary().replace("**", ""))
    ui = build_ui()
    kw = {"theme": ui._ac_theme} if getattr(ui, "_ac_theme", None) else {}
    ui.queue().launch(inbrowser=True, allowed_paths=[str(WORK_DIR)], **kw)
