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
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))  # supaya ui.py, scene.py, faces.py, game_mode.py selalu ditemukan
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

INTRO_OUTRO = [
    "sebelum kita mulai", "sebelum mulai", "absen", "halo guys", "halo semua", "hai guys", "selamat datang",
    "welcome back", "welcome to", "kembali lagi", "jangan lupa subscribe", "subscribe", "like dan share",
    "like, share", "nyalakan lonceng", "follow", "sampai jumpa", "terima kasih sudah menonton",
    "makasih yang udah nonton", "see you", "bye bye", "dadah", "sekian", "cek mic", "tes mic",
    "kedengeran gak", "kedengaran nggak", "kita mulai aja", "langsung aja kita", "live hari ini",
]
TITLE_FILLER = set("""kalo kalau dan yang terus tapi jadi itu ini aja nah ya kan sih dong deh lah tuh nih
gitu gini oke ok udah sama di ke dari buat untuk karena soalnya pokoknya kayak like and the to so but""".split())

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


def score_window(segments, i, j, energy, action=None, duration=0.0):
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
    sc = (1.2 * min(density, 4.0) + 0.6 * hooks / (L / 30) + 0.5 * punct / (L / 30)
          + 0.1 * min(nums, 10) + 1.0 * hook_open + 0.5 * ends_clean + 0.8 * en - 0.15 * gaps)
    if action is not None and len(action):
        # streaming game: aksi di layar/suara game ikut dinilai, jeda bicara tidak dihukum
        a, b = int(start / 0.5), max(int(start / 0.5) + 1, int(end / 0.5))
        seg = action[a:b] if a < len(action) else action[-1:]
        sc += 0.9 * float(seg.mean()) + 0.5 * float(seg.max()) + 0.12 * gaps
    # hindari pembukaan (salam, absen, cek mic) dan penutup (subscribe, sampai jumpa)
    sc -= 1.5 * sum(low.count(k) for k in INTRO_OUTRO)
    if duration > 300:
        if start < max(60.0, 0.03 * duration):
            sc -= 1.2
        if end > duration - max(45.0, 0.03 * duration):
            sc -= 1.0
    return sc


def fits(s, e, chosen):
    """Boleh dipilih kalau tidak tumpang tindih terlalu banyak dengan klip lain (maks 2,5 dtk)."""
    for c in chosen:
        ov = min(e, c["end"]) - max(s, c["start"])
        if ov > min(2.5, 0.12 * (e - s), 0.12 * (c["end"] - c["start"])):
            return False
    return True


def pref_features(segments, s, e, duration=0.0, action=None):
    import prefs
    return prefs.features(segments, s, e, duration, action, HOOK_WORDS)


def heuristic_highlights(segments, n_clips, min_len, max_len, energy, action=None, duration=0.0, pref=None):
    cands = candidate_windows(segments, min_len, max_len)
    if not cands:
        if not segments:
            return []
        s0 = segments[0]["start"]
        return [{"start": s0, "end": min(segments[-1]["end"], s0 + max_len),
                 "title": smart_title(segments[:3]), "score": 50}]
    import teacher
    import pro_algos as pro
    guru = teacher.Model()
    ctx = pro.Context(segments, energy, HOOK_WORDS, STOPWORDS)

    def total(i, j):
        sc = score_window(segments, i, j, energy, action, duration) + pro.score(ctx, i, j)
        if (pref is not None and pref.ok) or guru.ok:
            f = pref_features(segments, segments[i]["start"], segments[j]["end"], duration, action)
            if pref is not None and pref.ok:  # selera Anda dari 👍/👎
                sc += 2.5 * pref.bonus(f)
            sc += 2.0 * guru.bonus(f)  # meniru pilihan Claude sebelumnya
        return sc

    scored = sorted(((total(i, j), i, j) for i, j in cands), reverse=True)
    hi, lo = scored[0][0], scored[-1][0]
    chosen, picked = [], []
    for sc, i, j in scored:
        s, e = segments[i]["start"], segments[j]["end"]
        # keragaman: jangan pilih klip yang isinya mirip klip yang sudah terpilih
        if fits(s, e, chosen) and all(pro.similarity(ctx, (i, j), (pi, pj)) < 0.45 for _, pi, pj, _ in picked):
            pct = 100 if hi == lo else int(40 + 59 * (sc - lo) / (hi - lo))
            why = pro.top_signals(ctx, i, j)
            chosen.append({"start": s, "end": e, "title": "", "score": pct,
                           "reason": ("Dipilih algoritma karena: " + ", ".join(why)) if why else ""})
            picked.append((sc, i, j, chosen[-1]))
        if len(chosen) >= n_clips:
            break
    used = set()
    for sc, i, j, c in picked:  # klip terbaik memilih judul lebih dulu
        c["title"] = smart_title(segments[i:j + 1], avoid=used)
    return chosen


def smart_title(segs, max_words=7, avoid=None):
    """Judul hook tanpa AI: ambil kalimat paling 'menarik' di klip, potong rapi di batas kata.
    Kalimat di 'avoid' (sudah dipakai klip lain) dilewati supaya judul tidak kembar."""
    best, best_sc = None, -1e9
    for k, sg in enumerate(segs):
        t = sg["text"].strip()
        lw = t.lower()
        if not t or (avoid is not None and t in avoid):
            continue
        sc = (2.0 * sum(lw.count(h) for h in HOOK_WORDS) + 1.5 * t.count("?") + 1.2 * t.count("!")
              - 3.0 * sum(lw.count(x) for x in INTRO_OUTRO) - 0.3 * k)
        n = len(t.split())
        if 3 <= n <= 14:
            sc += 1.0
        if sc > best_sc:
            best, best_sc = t, sc
    if not best:
        return "Momen seru"
    if avoid is not None:
        avoid.add(best)
    words = re.sub(r"\s+", " ", best).split(" ")
    # potong di tanda baca pertama kalau kalimatnya panjang
    out = []
    for w in words:
        out.append(w)
        if len(out) >= 3 and w.endswith((".", "!", "?")):
            break
        if len(out) >= max_words:
            break
    while len(out) > 2 and out[-1].strip(",.;:!?").lower() in TITLE_FILLER:
        out.pop()
    t = " ".join(out).strip(" ,;:-")
    t = t.lstrip("-–— ")
    return t[:1].upper() + t[1:] if t else "Momen seru"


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
        "keep_alive": "5m", "options": {"temperature": 0.3, "num_ctx": 8192}})
    if r.status_code != 200:
        raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
    txt = r.json().get("response", "")
    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip()
    m = re.search(r"\{.*\}", txt, flags=re.S)
    return json.loads(m.group(0) if m else txt)


def llm_highlights(segments, n_clips, min_len, max_len, model, progress=None, action=None, duration=0.0,
                   errors=None, pref=None, visual=None, taste="", game_note=""):
    """AI lokal (Ollama) memilih momen + hook, caption per platform, alasan, suasana, puncak."""
    import local_ai
    import teacher
    found = local_ai.highlights(segments, n_clips, min_len, max_len, model, progress, action, duration, errors,
                                taste=taste, visual=visual, game_note=game_note,
                                examples=teacher.examples_text())
    guru = teacher.Model()
    for c in found:
        f = pref_features(segments, c["start"], c["end"], duration, action)
        c["_rank"] = c["score"]
        if pref is not None and pref.ok:
            c["_rank"] += 25 * pref.bonus(f)
        if guru.ok:
            c["_rank"] += 20 * guru.bonus(f)
    found.sort(key=lambda c: c.get("_rank", c["score"]), reverse=True)
    clips = []
    for c in found:
        if fits(c["start"], c["end"], clips):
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


def face_track(video, start, end, src_w, src_h, crop_w, offset_x=0, min_face_w=0, prefer_x=None):
    """Lacak wajah sepanjang klip. Kembalikan ekspresi FFmpeg untuk posisi x crop
    (kamera bergeser halus saat pembicara pindah), atau None kalau tidak ada wajah.
    src_w = lebar area yang dipotong (mulai dari offset_x di frame asli).
    Wajah lebih kecil dari min_face_w (thumbnail, karakter game jauh) diabaikan."""
    import cv2
    import numpy as np
    import faces as faces_mod
    det = faces_mod.get_detector()
    cap = cv2.VideoCapture(str(video))
    step = 0.5
    times, xs = [], []
    t = start
    while t < end:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if ok:
            cands = [(x, y, w, h) for (x, y, w, h) in det.detect(frame)
                     if w >= min_face_w and offset_x <= x + w / 2 <= offset_x + src_w]
            if cands:
                if prefer_x is not None or xs:
                    ref = xs[-1] + offset_x if xs else prefer_x
                    # utamakan wajah yang dekat posisi sebelumnya (hindari lompat ke wajah lain)
                    x, y, w, h = min(cands, key=lambda f: abs(f[0] + f[2] / 2 - ref) - 0.5 * f[2])
                else:
                    x, y, w, h = max(cands, key=lambda f: f[2] * f[3])
                times.append(t - start)
                xs.append(x + w / 2 - offset_x)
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
def keep_intervals(segments, s, e, max_gap=0.45, pad=0.12, quiet=None, qstep=0.1, fillers=True):
    """Bagian klip yang dipertahankan (waktu relatif klip).
    Jeda antar kata > max_gap dibuang, TAPI kalau 'quiet' (peta hening per 0,1 dtk) tersedia,
    hanya bagian yang benar-benar hening yang dibuang - suara game/musik/reaksi tetap ada."""
    words = [w for seg in segments for w in seg["words"] if w["e"] > s and w["s"] < e]
    if len(words) < 2:
        return [(0.0, e - s)]
    cuts = []  # (mulai, akhir) absolut yang dibuang
    for a, b in zip(words, words[1:]):
        g0, g1 = a["e"] + pad, b["s"] - pad
        if b["s"] - a["e"] <= max_gap or g1 <= g0:
            continue
        if quiet is None:
            cuts.append((g0, g1))
            continue
        # buang hanya potongan hening yang panjangnya > 0,35 dtk
        i0, i1 = int(g0 / qstep), int(g1 / qstep)
        run = None
        for i in range(i0, min(i1, len(quiet))):
            if quiet[i]:
                run = i if run is None else run
            else:
                if run is not None and (i - run) * qstep > 0.35:
                    cuts.append((run * qstep, i * qstep))
                run = None
        if run is not None and (min(i1, len(quiet)) - run) * qstep > 0.35:
            cuts.append((run * qstep, min(i1, len(quiet)) * qstep))
    if fillers:  # kata pengisi "eee", "emm", "anu" dipotong seperti jump cut
        import pro_algos
        cuts += pro_algos.filler_cuts(words, s, e)
    cuts.sort()
    out, cur = [], 0.0
    for c0, c1 in cuts:
        if c0 - s < cur:  # tumpang tindih dengan potongan sebelumnya
            c0 = cur + s
        c0, c1 = max(0.0, c0 - s), min(e - s, c1 - s)
        if c1 <= c0:
            continue
        out.append((cur, c0))
        cur = c1
    out.append((cur, e - s))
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
    w = w.strip().replace("{", "").replace("}", "").replace("\\", "")
    return w.strip("-–— ") if len(w.strip("-–— ")) else w


def build_ass(segments, start, end, out_path, mapper=None, subtitles=True, style="Kuning (TikTok)",
              size="Sedang", position="Bawah", hook_title=None, words_per_chunk=3, total_len=None,
              hook_y=None, animate=False, emphasis=False, watermark=""):
    mp = mapper or (lambda t: t)
    import effects
    primary, hl = SUB_STYLES.get(style, SUB_STYLES["Kuning (TikTok)"])
    fs = SUB_SIZES.get(size, 78)
    # posisi di dalam safe zone TikTok/Reels/Shorts (bawah 1920: caption & nama akun; atas: tab aplikasi)
    align, margin_v = {"Bawah": (2, 640), "Tengah": (5, 0), "Atas": (8, 380)}.get(position, (2, 640))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Black,{fs},{primary},&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{max(4, fs // 13)},2,{align},60,60,{margin_v},1
Style: Hook,Arial Black,64,&H00000000,&H000000FF,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,18,0,8,90,90,300,1
Style: Mark,Arial,38,&H60FFFFFF,&H000000FF,&H90000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,9,150,150,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if watermark and watermark.strip():
        lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time((total_len or 600) + 1)},Mark,,0,0,0,,"
                     f"{clean_text(watermark)[:40]}")
    if hook_title:
        dur = min(4.0, total_len or 4.0)
        lines.append(f"Dialogue: 1,{ass_time(0)},{ass_time(dur)},Hook,,0,0,0,,"
                     f"{{\\fad(150,250)" + (f"\\an5\\pos(540,{hook_y})" if hook_y else "") + "}"
                     f"{clean_text(hook_title).rstrip('.').rstrip(',')}")
    if subtitles:
        words = []
        for s in segments:
            if s["end"] < start or s["start"] > end:
                continue
            if s["words"]:
                import pro_algos
                words += [w for w in s["words"] if w["e"] > start and w["s"] < end
                          and not pro_algos.is_filler(w["w"])]
            else:
                toks = s["text"].split()
                d = (s["end"] - s["start"]) / max(1, len(toks))
                words += [{"w": " " + t, "s": s["start"] + k * d, "e": s["start"] + (k + 1) * d}
                          for k, t in enumerate(toks)]
        T = lambda t: mp(min(max(t, start), end) - start)
        # potongan subtitle: maks N kata, berhenti di akhir kalimat atau jeda panjang
        words = [w for w in words if clean_text(w["w"])]
        chunks, cur = [], []
        for idx, w in enumerate(words):
            cur.append(w)
            nxt = words[idx + 1] if idx + 1 < len(words) else None
            end_sent = clean_text(w["w"]).endswith((".", "!", "?", ","))
            long_gap = nxt is not None and nxt["s"] - w["e"] > 0.6
            if len(cur) >= words_per_chunk or end_sent or long_gap or nxt is None:
                chunks.append(cur)
                cur = []
        for ci, chunk in enumerate(chunks):
            nxt = chunks[ci + 1][0] if ci + 1 < len(chunks) else None
            ce = T(chunk[-1]["e"])
            if nxt is not None and nxt["s"] - chunk[-1]["e"] < 0.6:
                ce = max(ce, T(nxt["s"]))  # sambung ke potongan berikut supaya tidak berkedip
            else:
                ce = ce + 0.25
            first = True
            for k, w in enumerate(chunk):
                ws = T(w["s"])
                we = T(chunk[k + 1]["s"]) if k + 1 < len(chunk) else ce
                if we - ws < 0.02:
                    continue
                parts = []
                for m, w2 in enumerate(chunk):
                    txt = clean_text(w2["w"]).upper().rstrip(",")
                    hot = emphasis and effects.EMPHASIS.search(clean_text(w2["w"]).lower())
                    if hot:  # kata penting: merah-oranye & sedikit lebih besar
                        sc = 122 if m == k else 112
                        parts.append(f"{{\\c&H00335CFF&\\fscx{sc}\\fscy{sc}}}{txt}"
                                     f"{{\\c{primary}&\\fscx100\\fscy100}}")
                    elif m == k:
                        parts.append(f"{{\\c{hl}&}}{txt}{{\\c{primary}&}}")
                    else:
                        parts.append(txt)
                pop = ""
                if animate and first:  # potongan baru "muncul" membesar lalu mengecil
                    pop = "{\\fscx70\\fscy70\\t(0,90,\\fscx112\\fscy112)\\t(90,170,\\fscx100\\fscy100)}"
                first = False
                lines.append(f"Dialogue: 0,{ass_time(ws)},{ass_time(we)},Default,,0,0,0,,{pop}{' '.join(parts)}")
    Path(out_path).write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# Render klip
# --------------------------------------------------------------------------
def render_clip(video, src_w, src_h, has_audio, clip, out_path, mode, ass_path, use_nvenc,
                intervals=None, facecam=None, scene=None, fx=None):
    fx_cfg = fx or {}  # disimpan dulu: nama 'fx' dipakai lagi untuk posisi facecam di bawah
    W, H = 1080, 1920
    s, e = clip["start"], clip["end"]
    dur = e - s
    scene = scene or {}
    if facecam is None:
        facecam = scene.get("facecam")

    # 1) buang bagian layar yang diam (tab browser, taskbar, bingkai) kecuali mode "Asli"
    off_x = off_y = 0
    precrop = ""
    if src_w and mode != "Asli (tanpa crop)" and (scene.get("content") or facecam):
        import scene as scene_mod
        rx, ry, rw, rh = scene_mod.region_with_facecam(scene, src_w, src_h)
        if rw < src_w or rh < src_h:
            precrop = f"crop={rw}:{rh}:{rx}:{ry},"
            off_x, off_y = rx, ry
            src_w, src_h = rw, rh
    if facecam:
        fx, fy, fw, fh = facecam
        facecam = [max(0, fx - off_x), max(0, fy - off_y), fw, fh]
        facecam[2] = min(fw, src_w - facecam[0]) // 2 * 2
        facecam[3] = min(fh, src_h - facecam[1]) // 2 * 2

    # 2) layout otomatis
    if mode.startswith("Otomatis"):
        if facecam:
            mode = "Facecam + gameplay (streamer)"
        elif scene.get("person"):
            mode = "Ikuti wajah (9:16)"
        else:
            mode = "Gameplay kotak tengah + blur"
    if mode.startswith("Facecam") and not facecam:
        mode = "Gameplay kotak tengah + blur"  # facecam tidak ditemukan

    fc_size = fx_cfg.get("facecam_size", "1/3")
    stack_hf = None  # tinggi panel facecam kalau layout facecam-atas dipakai
    if mode.startswith("Facecam") and facecam and src_w and fc_size == "pip":
        # gameplay penuh 9:16 + facecam kecil di kanan atas (di dalam safe zone, di atas kolom tombol TikTok)
        import scene as scene_mod
        PW, PH = 420, 316
        fcrop = scene_mod.facecam_crop(scene, src_w, src_h, PW, PH, off_x, off_y, face_pos=0.5) or facecam
        fx, fy, fw, fh = fcrop
        g = scene.get("game")
        if g:
            ax, ay = max(0, g[0] - off_x), max(0, g[1] - off_y)
            aw, ah = min(g[2], src_w - ax), min(g[3], src_h - ay)
        else:
            ax, ay, aw, ah = 0, 0, src_w, src_h
        gw = min(aw, int(ah * W / H)) // 2 * 2
        gh = ah // 2 * 2
        centre = ax + (aw - gw) // 2
        ffx, ffy, ffw, ffh = facecam  # posisi facecam asli: jangan ikut tampil di gameplay
        gx, best_ov = centre, None
        for cand in sorted({centre, ax, ax + aw - gw}, key=lambda v: abs(v - centre)):
            ov = max(0, min(cand + gw, ffx + ffw) - max(cand, ffx)) * max(0, min(ay + gh, ffy + ffh) - max(ay, ffy))
            if best_ov is None or ov < best_ov - 0.25 * ffw * ffh:
                gx, best_ov = cand, ov
        mask = effects_mask(PW, PH, 36)
        plate = effects_mask(PW + 14, PH + 14, 42, rgba=True)
        pre = (f"{precrop}split=2[fa][fb];"
               f"[fb]crop={gw}:{gh}:{gx}:{ay},scale={W}:{H},setsar=1[bgp];"
               f"[fa]crop={fw}:{fh}:{fx}:{fy},scale={PW}:{PH},setsar=1,format=rgba[pip0];"
               f"movie={Path(mask).name},format=gray,scale={PW}:{PH}[pm];[pip0][pm]alphamerge[pip];"
               f"movie={Path(plate).name}[pl];[bgp][pl]overlay=x={W - PW - 150 - 7}:y={268 - 7}[bgb];"
               f"[bgb][pip]overlay=x={W - PW - 150}:y=268,setsar=1")
        shutil.copy(mask, Path(out_path).parent / Path(mask).name)
        shutil.copy(plate, Path(out_path).parent / Path(plate).name)
    elif mode.startswith("Facecam") and facecam and src_w:
        import scene as scene_mod
        HF = {"1/3": 640, "40%": 768, "1/2": 960}.get(fc_size, 640)
        HG = H - HF
        stack_hf = HF
        fcrop = scene_mod.facecam_crop(scene, src_w, src_h, W, HF, off_x, off_y)
        fx, fy, fw, fh = fcrop or facecam
        target = W / HG
        g = scene.get("game")
        if g:  # area game tanpa facecam (relatif terhadap potongan)
            ax, ay = max(0, g[0] - off_x), max(0, g[1] - off_y)
            aw, ah = min(g[2], src_w - ax), min(g[3], src_h - ay)
        else:
            ax, ay, aw, ah = 0, 0, src_w, src_h
        if aw / ah > target:
            gw, gh = int(ah * target) // 2 * 2, ah // 2 * 2
            gy = ay
            centre = ax + (aw - gw) // 2
            # posisi gameplay: utamakan tengah, tapi hindari menampilkan facecam dua kali
            best_gx, best_ov = centre, None
            for gx in sorted({centre, ax, ax + aw - gw}, key=lambda v: abs(v - centre)):
                ov = max(0, min(gx + gw, fx + fw) - max(gx, fx)) * max(0, min(gy + gh, fy + fh) - max(gy, fy))
                if best_ov is None or ov < best_ov - 0.25 * fw * fh:
                    best_gx, best_ov = gx, ov
        else:
            gw, gh = aw // 2 * 2, int(aw / target) // 2 * 2
            best_gx, gy = ax, ay + (ah - gh) // 2
        pre = (f"{precrop}split=2[fa][fb];[fa]crop={fw}:{fh}:{fx}:{fy},scale={W}:{HF},setsar=1[top];"
               f"[fb]crop={gw}:{gh}:{best_gx}:{gy},scale={W}:{HG},setsar=1[bot];"
               f"[top][bot]vstack=2,setsar=1")
    elif mode == "Gameplay kotak tengah + blur" and src_w:
        bw = min(src_w, int(src_h * 1.2)) // 2 * 2
        bx = (src_w - bw) // 2
        pre = (f"{precrop}split=2[a0][b0];[a0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
               f"scale=270:480,boxblur=10:2,scale={W}:{H},eq=brightness=-0.12[bg];"
               f"[b0]crop={bw}:{src_h // 2 * 2}:{bx}:0,scale={W}:-2[fg];"
               f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    elif mode == "Blur background (video utuh)" or src_w == 0:
        pre = (f"{precrop}split=2[a0][b0];[a0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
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
                    fwmin = max(0.05 * (src_w + off_x), 0.5 * scene.get("face_w", 0))
                    fx_ = face_track(video, s, e, src_w, src_h, cw, offset_x=off_x, min_face_w=fwmin)
                    if fx_:
                        xexpr = fx_
                except Exception as ex:
                    print("Deteksi wajah gagal, pakai tengah:", ex)
            pre = f"{precrop}crop=w={cw}:h={ch}:x='{xexpr}':y=0,scale={W}:{H},setsar=1"
        else:
            pre = f"{precrop}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"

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
    # ---------------- Efek PRO ----------------
    import effects
    fx = fx_cfg
    extra = []  # input tambahan (gambar emoji, logo, sound effect)

    def add_input(path):
        extra.extend(["-i", str(path)])
        return len(extra) // 2  # indeks input (0 = video)

    chain = []
    if fx.get("lut"):  # color grading dari file .cube (mis. buatan ProLuth), dicampur sesuai kekuatan
        shutil.copy(fx["lut"], Path(out_path).parent / "grade.cube")
        strength = max(0.0, min(1.0, float(fx.get("lut_strength", 1.0))))
        if strength >= 0.99:
            graph += f";{vlabel}lut3d=file=grade.cube:interp=tetrahedral[vlut]"
        else:
            graph += (f";{vlabel}format=yuv420p,split[lo][lg];[lg]lut3d=file=grade.cube:interp=tetrahedral[lgo];"
                      f"[lo][lgo]blend=all_mode=normal:all_opacity={strength:.2f}[vlut]")
        vlabel = "[vlut]"
    elif fx.get("color"):
        chain.append(effects.color_filter())
    face_zoom = bool(fx.get("face_zoom") and stack_hf and fx.get("zoom_times"))
    if (fx.get("zoom") or fx.get("zoom_times")) and not face_zoom:
        chain.append(effects.zoom_filter(fx.get("zoom") or fx["zoom_times"]))
    if face_zoom:
        # hanya panel wajah yang zoom (25%) saat teriak/kaget; gameplay tetap utuh
        HG_ = H - stack_hf
        pre_chain = ",".join(chain) if chain else "null"
        graph += (f";{vlabel}{pre_chain},split=2[fzt][fzb];"
                  f"[fzt]crop={W}:{stack_hf}:0:0,{effects.zoom_filter(fx['zoom_times'], 0.25, W, stack_hf, 0.45)}[fzt2];"
                  f"[fzb]crop={W}:{HG_}:0:{stack_hf}[fzb2];[fzt2][fzb2]vstack=2[vfz]")
        vlabel, chain = "[vfz]", []
    if fx.get("sharpen"):
        chain.append(effects_sharpen())
    chain.append(f"ass={Path(ass_path).name}" if ass_path else "null")
    graph += f";{vlabel}{','.join(chain)}[fx0]"
    cur, n_ = "[fx0]", 0
    for (t0, t1, png, ey) in fx.get("emoji", []):
        i = add_input(png)
        n_ += 1
        graph += (f";{cur}[{i}:v]overlay=x=(W-w)/2:y='{ey}-50*max(0,1-(t-{t0:.3f})/0.2)'"
                  f":enable='between(t,{t0:.3f},{t1:.3f})'[fx{n_}]")
        cur = f"[fx{n_}]"
    if fx.get("logo"):
        i = add_input(fx["logo"])
        graph += f";[{i}:v]scale=150:-1,format=rgba,colorchannelmixer=aa=0.85[lg];{cur}[lg]overlay=x=70:y=250[fxl]"
        cur = "[fxl]"
    if fx.get("bar") and fx.get("total"):
        T_ = fx["total"]
        graph += (f";color=c=0xEC4899:s=1080x10:r=30[pbc];{cur}drawbox=x=0:y=ih-10:w=iw:h=10:"
                  f"color=black@0.5:t=fill[pbk];[pbk][pbc]overlay=x='-w+w*t/{T_:.3f}':y=H-10:shortest=1[fxb]")
        cur = "[fxb]"
    graph += f";{cur}null[v]"

    sfx = fx.get("sfx")
    if sfx and alabel:
        A = "[0:a]" if alabel == "0:a?" else alabel
        mix = [A]
        wi = add_input(sfx["whoosh"])
        graph += f";[{wi}:a]volume=0.5,apad[sw]"
        mix.append("[sw]")
        booms = sfx.get("booms", [])
        if booms:
            bi = add_input(sfx["boom"])
            graph += f";[{bi}:a]asplit={len(booms)}" + "".join(f"[bs{k}]" for k in range(len(booms)))
            for k, tb in enumerate(booms):
                ms = int(tb * 1000)
                graph += f";[bs{k}]adelay={ms}|{ms},volume=0.75,apad[bd{k}]"
                mix.append(f"[bd{k}]")
        K = len(mix)
        graph += f";{''.join(mix)}amix=inputs={K}:duration=first:dropout_transition=0,volume={K}[aout]"
        alabel = "[aout]"

    if fx.get("audio_pro") and alabel:
        import pro_algos
        A = "[0:a]" if alabel == "0:a?" else alabel
        graph += f";{A}{pro_algos.AUDIO_PRO}[apro]"
        alabel = "[apro]"

    def enc_args(nv):
        if nv:
            return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21", "-b:v", "0"]
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]

    base = ["-ss", f"{s:.3f}", "-t", f"{dur:.3f}", "-i", str(video)] + extra + [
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
    finally:
        for tmpf in ["grade.cube"] + [x.name for x in Path(cwd).glob("mask_*.png")]:
            try:
                (Path(cwd) / tmpf).unlink()
            except Exception:
                pass


def effects_sharpen():
    import pro_algos
    return pro_algos.SHARPEN


def effects_mask(w, h, r, rgba=False):
    """PNG sudut membulat: topeng abu-abu (putih = terlihat), atau bingkai putih RGBA."""
    from PIL import Image, ImageDraw
    d = APP_DIR / "efek"
    d.mkdir(exist_ok=True)
    p = d / f"mask_{w}x{h}_{r}{'_rgba' if rgba else ''}.png"
    if not p.exists():
        if rgba:
            im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=(255, 255, 255, 235))
        else:
            im = Image.new("L", (w, h), 0)
            ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
        im.save(p)
    return str(p)


SAFE_TOP, SAFE_BOTTOM, SAFE_LEFT = 230, 500, 60
SAFE_RIGHT_COL = (920, 820)  # kolom tombol like/komentar/share: x mulai 920, y mulai 820


def safezone_preview(video, out_jpg, at=None):
    """Gambar 1 frame klip + area yang tertutup tampilan TikTok/Reels/Shorts (merah) dan area aman (hijau)."""
    from PIL import Image, ImageDraw, ImageFont
    tmp = Path(out_jpg).with_suffix(".src.jpg")
    dur = probe_video(video)[0] or 6
    t = at if at is not None else min(max(1.0, dur * 0.4), max(0.0, dur - 0.5))
    run_ffmpeg(["-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "3", str(tmp)])
    im = Image.open(tmp).convert("RGBA").resize((1080, 1920))
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    red = (239, 68, 68, 105)
    d.rectangle((0, 0, 1080, SAFE_TOP), fill=red)
    d.rectangle((0, 1920 - SAFE_BOTTOM, 1080, 1920), fill=red)
    d.rectangle((0, SAFE_TOP, SAFE_LEFT, 1920 - SAFE_BOTTOM), fill=red)
    d.rectangle((SAFE_RIGHT_COL[0], SAFE_RIGHT_COL[1], 1080, 1920 - SAFE_BOTTOM), fill=red)
    green = (34, 197, 94, 255)
    for k in range(0, 4):
        d.rectangle((SAFE_LEFT + k, SAFE_TOP + k, 1080 - 60 - k, 1920 - SAFE_BOTTOM - k), outline=green)
    try:
        font = ImageFont.truetype("arialbd.ttf", 34)
    except Exception:
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", 34)
        except Exception:
            font = ImageFont.load_default()
    def label(xy, txt):
        d.text(xy, txt, fill=(255, 255, 255, 255), font=font, stroke_width=4, stroke_fill=(0, 0, 0, 255))
    label((80, 90), "Tab & profil aplikasi")
    label((80, 1920 - SAFE_BOTTOM + 60), "Caption, nama akun, musik")
    label((80, 1920 - SAFE_BOTTOM + 110), "(TikTok / Reels / Shorts)")
    label((SAFE_RIGHT_COL[0] - 330, SAFE_RIGHT_COL[1] - 50), "Tombol like/komen/share")
    label((80, SAFE_TOP + 20), "AREA AMAN")
    out = Image.alpha_composite(im, ov).convert("RGB").resize((540, 960))
    out.save(out_jpg, quality=88)
    try:
        tmp.unlink()
    except Exception:
        pass
    return out_jpg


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


def action_curve(rms, flux, motion, segments=None):
    """Seberapa 'ramai' gameplay per 0,5 detik (z-score, dihaluskan 2 detik)."""
    import numpy as np
    import game_mode
    raw = 0.35 * game_mode._zs(flux) + 0.25 * game_mode._zs(rms) + 0.30 * game_mode._zs(motion)
    if segments:
        hype, _ = game_mode.voice_hype(segments, len(raw))
        raw = raw + 0.5 * hype
    return game_mode._smooth(np.asarray(raw, dtype="float32"), 4)


def layout_label(mode, scene):
    if not mode.startswith("Otomatis"):
        return mode
    if scene.get("facecam"):
        return "Otomatis → Facecam di atas + gameplay di bawah"
    if scene.get("person"):
        return "Otomatis → Ikuti wajah"
    return "Otomatis → Gameplay kotak tengah + blur"


def make_series(clips, segments, parts, mn, mx, duration, manual=False):
    """Pecah tiap momen jadi seri berurutan: Part 1 = momennya, Part 2/3 = lanjutan setelahnya."""
    if parts <= 1 or manual or not clips:
        return clips
    out = []
    for sid, c in enumerate(clips):
        L = c["end"] - c["start"]
        group = [dict(c, part=1, series=sid, base_title=c["title"])]
        st = c["end"]
        for k in range(2, parts + 1):
            target = max(mn, min(L, mx))
            after = [x for x in segments if x["start"] >= st - 0.05] if segments else []
            if after and after[0]["start"] - st <= 6.0:
                # lanjutan berdasarkan kalimat berikutnya
                s0 = st if after[0]["start"] - st < 1.5 else after[0]["start"] - 0.8
                e0 = s0
                for x in after:
                    if x["end"] - s0 > mx:
                        break
                    e0 = x["end"]
                    if e0 - s0 >= target:
                        break
            else:
                # tidak ada omongan dekat (mis. sedang main game) -> lanjut berdasarkan waktu
                s0, e0 = st, min(duration, st + target)
                inside = [x for x in segments if x["start"] < e0 < x["end"]]
                if inside:  # jangan potong di tengah kalimat
                    x = inside[0]
                    e0 = x["end"] if x["end"] - s0 <= mx else x["start"]
            if e0 - s0 < mn * 0.6 or s0 >= duration - 1:
                break
            group.append({"start": s0, "end": e0, "title": c["title"], "base_title": c["title"],
                          "score": c["score"], "part": k, "series": sid,
                          "hashtags": c.get("hashtags"), "caption": None})
            st = e0
        for g in group:
            g["of"] = len(group)
            if len(group) > 1:
                g["title"] = f"{g['base_title']} (Part {g['part']})"
        out += group
    return out


def attach_templates(out, c, opts, use_intro, use_outro, has_audio, whoosh=None, gamey=False):
    """Render intro/outro HyperFrames untuk klip ini lalu gabungkan. Kembalikan tambahan durasi."""
    import hf_templates
    tdir = Path(out).parent / "_tpl"
    tdir.mkdir(exist_ok=True)
    stem = Path(out).stem
    handle = (opts.get("watermark") or "").strip()
    intro = outro = None
    added = 0.0
    if use_intro:
        bg = hf_templates.frame(out, tdir / f"{stem}_first.jpg", FFMPEG)
        title = re.sub(r"\.\.\.$", "", c.get("base_title") or c["title"]).strip()
        tag = opts.get("tpl_tag") or ("🎮 MOMEN EPIC" if gamey else "🔥 TONTON SAMPAI HABIS")
        if c.get("of", 1) > 1:
            tag = f"📺 PART {c['part']} / {c['of']}"
        intro = hf_templates.render("intro", {
            "title": title, "highlight": hf_templates.pick_highlight(title),
            "tag": tag,
            "handle": handle}, tdir / f"{stem}_intro.mp4", bg=bg, ffmpeg=FFMPEG)
        added += 1.8
    if use_outro:
        bg = hf_templates.frame(out, tdir / f"{stem}_last.jpg", FFMPEG, at_end=True)
        letters = re.findall(r"[A-Za-z0-9]", handle)
        outro = hf_templates.render("outro", {
            "handle": handle,
            "cta": (f"LANJUT PART {c['part'] + 1}" if c.get("of", 1) > c.get("part", 1)
                    else (opts.get("tpl_cta") or "FOLLOW UNTUK PART 2").strip()),
            "initial": letters[0] if letters else "★", "has_logo": "1" if opts.get("logo") else "0"},
            tdir / f"{stem}_outro.mp4", bg=bg, logo=opts.get("logo"), ffmpeg=FFMPEG)
        added += 2.4
    tmp = Path(out).with_name(stem + "_tpl.mp4")
    hf_templates.attach(out, intro, outro, tmp, run_ffmpeg, FFMPEG, HW["nvenc"], has_audio, whoosh)
    os.replace(tmp, out)
    shutil.rmtree(tdir, ignore_errors=True)
    return added


def cold_open(out, peak, has_audio, use_nvenc, dur=2.2):
    """Teaser: potongan ~2 detik momen puncak diputar DI AWAL, lalu kilatan putih, lalu klip dari awal."""
    total = probe_video(out)[0]
    if total < 8:
        return 0.0
    a = max(0.0, min(peak - dur * 0.45, total - dur - 0.1))
    b = a + dur
    fl = 0.14
    g = (f"[0:v]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS,"
         f"fade=t=out:st={dur - fl:.3f}:d={fl}:color=white[tv];"
         f"[0:v]trim=0,setpts=PTS-STARTPTS,fade=t=in:st=0:d=0.18:color=white[mv];")
    if has_audio:
        g += (f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.05,"
              f"afade=t=out:st={dur - 0.1:.3f}:d=0.1[ta];[0:a]asetpts=PTS-STARTPTS[ma];"
              "[tv][ta][mv][ma]concat=n=2:v=1:a=1[v][a]")
        maps = ["-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "160k"]
    else:
        g += "[tv][mv]concat=n=2:v=1:a=0[v]"
        maps = ["-map", "[v]"]
    tmp = Path(out).with_name(Path(out).stem + "_co.mp4")
    base = ["-i", str(out), "-filter_complex", g] + maps + ["-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    enc = (["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-b:v", "0"] if use_nvenc
           else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"])
    try:
        run_ffmpeg(base + enc + [str(tmp)])
    except RuntimeError:
        if not use_nvenc:
            raise
        run_ffmpeg(base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(tmp)])
    os.replace(tmp, out)
    return dur


CLAUDE_MODE = "Claude API (berbayar)"
CLAUDE_MOOD = {"horor": "horor", "lucu": "lucu", "aksi": "aksi", "emosional": "malam",
               "informatif": "natural", "natural": "natural"}


def claude_highlights(video, segments, n, mn, mx, opts, action, duration, pref, prog, log, content):
    """Pilih klip dengan Claude API. Kembalikan list klip (kosong kalau gagal -> fallback)."""
    import claude_ai
    import effects
    import prefs
    st = effects.load_settings()
    key = claude_ai.get_key(st.get("claude_key"))
    if not key:
        log.append("⚠️ Claude API dipilih tapi API key belum diisi (panel 🧠 Otak AI) — pakai AI lokal/algoritma.")
        return []
    model = claude_ai.MODELS.get(opts.get("claude_model") or "", "claude-sonnet-5-5")
    frames = None
    n_frames = 0
    if opts.get("claude_vision"):
        try:
            prog(0.05, "Mengambil cuplikan gambar untuk Claude...")
            frames = claude_ai.grab_frames(FFMPEG, video, claude_ai.frame_times(duration, action))
            n_frames = len(frames)
        except Exception as ex:
            print("Cuplikan gambar gagal:", ex)
    it, ot, est = claude_ai.estimate(segments, model, action, n_frames, n)
    print(f"[claude] perkiraan {it} token masuk, ~{ot} keluar ≈ ${est:.3f}")
    taste = ""
    try:
        if pref.ok:
            taste = re.sub(r"[*_`#]", "", prefs.summary()).replace("\n", " ")[:600]
    except Exception:
        pass
    note = ""
    if content.startswith("Game") or content.startswith("Streaming"):
        note = (f"Ini rekaman {'streaming ' if content.startswith('Streaming') else ''}game {opts.get('game') or ''}. "
                "Utamakan momen aksi 🔥 yang disertai reaksi/teriakan streamer, mulai klip ~2-4 detik sebelum aksi.")
    try:
        clips, info = claude_ai.select_clips(
            segments, n, mn, mx, key, model, st.get("claude_workspace"), content, opts.get("game") or "",
            action, duration, taste, frames,
            progress=lambda f, m: prog(0.1 + 0.85 * f, m), fits=fits, extra_note=note)
    except claude_ai.ClaudeError as ex:
        log.append(f"⚠️ {ex} — pakai AI lokal/algoritma.")
        return []
    except Exception as ex:
        log.append(f"⚠️ Claude API gagal: {str(ex)[:200]} — pakai AI lokal/algoritma.")
        return []
    name = next((k.split(" (")[0] for k, v in claude_ai.MODELS.items() if v == model), model)
    log.append(f"🧠 Highlight dipilih oleh **Claude {name}**"
               + (f" + melihat {n_frames} gambar" if n_frames else "")
               + f" · {info['in_tok']:,} token masuk / {info['out_tok']:,} keluar · biaya ≈ **${info['cost']:.3f}**"
               f" (≈ Rp{info['cost'] * 16500:,.0f})".replace(",", "."))
    try:  # simpan sebagai pelajaran untuk AI lokal ("Guru Claude")
        import teacher
        chosen = [pref_features(segments, c["start"], c["end"], duration, action) for c in clips]
        rejected = []
        for c in heuristic_highlights(segments, n * 3, mn, mx, audio_energy(video), action, duration):
            ov = max((min(c["end"], k["end"]) - max(c["start"], k["start"])) / max(1e-6, c["end"] - c["start"])
                     for k in clips)
            if ov < 0.3:
                rejected.append(pref_features(segments, c["start"], c["end"], duration, action))
        ex = [{"text": text_between(segments, c["start"], c["end"]), "hook_text": c["title"],
               "title": c.get("post_title"), "caption_tiktok": c.get("caption"),
               "caption_reels": c.get("caption_reels"), "title_shorts": c.get("title_shorts"),
               "hashtags": c.get("hashtags"), "mood": c.get("mood"), "reason": c.get("reason"),
               "score": c.get("score")} for c in clips]
        teacher.learn(chosen, rejected, ex, content, info.get("dataset"))
    except Exception as ex_:
        print("Guru Claude gagal menyimpan:", ex_)
    try:
        st2 = effects.load_settings()
        st2["claude_spent"] = round(float(st2.get("claude_spent", 0)) + info["cost"], 4)
        effects.save_settings(**st2)
    except Exception:
        pass
    return clips


def process_one(url, upload, opts, prog, job_root):
    import game_mode
    import scene as scene_mod
    log = []
    video, title, cdir = get_source(url, upload, prog.sub(0.0, 0.1))
    duration, w, h, has_audio = probe_video(video)
    log.append(f"🎬 **{title}** — {duration / 60:.1f} menit, {w}x{h}")
    job = job_root / safe_name(title, 40)
    job.mkdir(parents=True, exist_ok=True)

    content = opts.get("content", "")
    is_game = content.startswith("Game")
    is_stream = content.startswith("Streaming")
    n = int(opts["n_clips"])
    mn, mx = sorted((opts["min_len"], opts["max_len"]))

    # --- transkripsi ---
    segments = []
    if not is_game or (opts.get("game_voice") and has_audio):
        p = prog.sub(0.1, 0.5)
        p(0, "Memuat model transkripsi (unduh otomatis saat pertama kali)...")
        segments, lang, cached = get_transcript(video, cdir, opts["language"], opts["whisper"], p)
        if not segments and not is_game:
            raise RuntimeError("Tidak ada ucapan yang terdeteksi di video ini. "
                               "Kalau ini video game tanpa omongan, pilih Jenis video: Game.")
        log.append(f"Bahasa: {lang} · {len(segments)} kalimat" + (" · transkrip dari cache ⚡" if cached else ""))
        (job / "transkrip.txt").write_text(
            "\n".join(f"[{ass_time(s['start'])}] {s['text']}" for s in segments), encoding="utf-8")

    # --- analisis layar (area game, facecam) ---
    p = prog.sub(0.5, 0.55)
    p(0, "Menganalisis tata letak layar (facecam, area game)...")
    scene = {}
    try:
        import faces as faces_mod
        scene = scene_mod.analyze(video, w, h, duration, faces_mod.get_detector(), cdir)
    except Exception as ex:
        print("Analisis layar gagal:", ex)
    notes = []
    if scene.get("content"):
        notes.append("bagian layar yang diam (tab browser/taskbar) dibuang")
    if scene.get("facecam"):
        notes.append("facecam terdeteksi")
    log.append(f"🖼️ Layout: {layout_label(opts['crop'], scene)}" + (f" ({', '.join(notes)})" if notes else ""))

    # --- sinyal aksi game & peta hening ---
    action = None
    rms = flux = motion = None
    if is_game or is_stream:
        p = prog.sub(0.55, 0.68)
        rms, flux, motion = game_mode.get_features(FFMPEG, video, duration, cdir, NO_WINDOW, has_audio, p)
        action = action_curve(rms, flux, motion, segments)
    quiet = None
    if has_audio and opts["remove_silence"] and not is_game:
        try:
            quiet = game_mode.quiet_mask(game_mode.loudness_track(FFMPEG, video, cdir, NO_WINDOW))
        except Exception as ex:
            print("Peta hening gagal:", ex)

    # --- pilih momen ---
    import prefs
    pref = prefs.Model()
    if pref.ok:
        log.append(f"🧠 Selera Anda ikut dipakai memilih momen ({pref.n} penilaian, pengaruh {int(pref.strength * 100)}%)")
    clips = []
    manual = parse_manual_ranges(opts["manual"], duration)
    p = prog.sub(0.68, 0.75)
    if manual:
        for s, e, t in manual:
            sg = [x for x in segments if x["end"] > s and x["start"] < e]
            clips.append({"start": s, "end": e, "title": t or (smart_title(sg) if sg else "MOMEN EPIC"),
                          "score": "-"})
        log.append(f"Memakai {len(clips)} rentang manual.")
    elif opts.get("ai_mode") == CLAUDE_MODE and len(segments) >= 3 and (
            clips := claude_highlights(video, segments, n, mn, mx, opts, action, duration, pref, p, log, content)):
        if len(clips) < n:  # tambahan dari algoritma kalau Claude memberi lebih sedikit
            extra = (game_mode.game_highlights(rms, flux, motion, segments, n, mn, mx, duration, opts["game"])
                     if is_game else
                     heuristic_highlights(segments, n, mn, mx, audio_energy(video), action, duration, pref))
            got = len(clips)
            for c in extra:
                if len(clips) >= n:
                    break
                if fits(c["start"], c["end"], clips):
                    clips.append(c)
            if len(clips) > got:
                log.append(f"➕ Claude menemukan {got} momen kuat; {len(clips) - got} klip tambahan dari algoritma.")
    elif is_game:
        clips = game_mode.game_highlights(rms, flux, motion, segments, n * 2 if pref.ok else n, mn, mx,
                                          duration, opts["game"])
        if pref.ok and len(clips) > n:  # urutkan ulang dengan selera Anda, ambil n terbaik
            for c in clips:
                c["_rank"] = c["score"] + 30 * pref.bonus(pref_features(segments, c["start"], c["end"], duration,
                                                                        action_curve(rms, flux, motion, segments)))
            clips = sorted(clips, key=lambda c: c["_rank"], reverse=True)[:n]
        log.append("🎮 Highlight game dipilih dari suara aksi, gerakan layar"
                   + (" & suara announcer/streamer." if segments else "."))
    else:
        used_llm = False
        llm = ollama_model() if opts["ai_mode"] != "Algoritma bawaan" else None
        if opts["ai_mode"] == "AI lokal (Ollama)" and not llm:
            log.append("⚠️ Ollama tidak berjalan / belum ada model — pakai algoritma bawaan.")
        if llm:
            # kosongkan VRAM dari model transkripsi supaya Ollama muat di GPU
            _MODEL_CACHE.clear()
            import gc
            gc.collect()
            errs = []
            import local_ai
            import teacher
            visual = None
            vis_note = ""
            if opts.get("local_vision"):
                vm = local_ai.vision_model(llm)
                if not vm:
                    log.append(f"⚠️ 'AI lokal melihat gambar' butuh model vision. Jalankan di CMD: "
                               f"`ollama pull {local_ai.VISION_SUGGEST}` — dilewati dulu.")
                else:
                    try:
                        fr = __import__("claude_ai").grab_frames(
                            FFMPEG, video, __import__("claude_ai").frame_times(duration, action, 16, 8))
                        visual = local_ai.describe_frames(vm, fr, lambda f, m: p(0.4 * f, m))
                        if vm != llm:
                            local_ai.unload(vm)  # kosongkan VRAM untuk model teks
                        vis_note = f" + melihat {len(visual)} gambar ({vm})"
                    except Exception as ex:
                        log.append(f"⚠️ AI lokal gagal melihat gambar: {str(ex)[:120]}")
            taste = ""
            try:
                if pref.ok:
                    taste = re.sub(r"[*_`#]", "", prefs.summary()).replace("\n", " ")[:400]
            except Exception:
                pass
            gnote = (f"Ini rekaman streaming game {opts.get('game') or ''}. Mulai klip ~2-4 detik sebelum aksi."
                     if is_stream else "")
            try:
                clips = llm_highlights(segments, n, mn, mx, llm, (lambda f, m: p(0.4 + 0.6 * f, m)) if visual else p,
                                       action=action, duration=duration, errors=errs, pref=pref, visual=visual,
                                       taste=taste, game_note=gnote)
            except Exception as e:
                errs.append(str(e)[:200])
            if clips:
                used_llm = True
                g_sum = teacher.summary()
                log.append(f"🤖 Highlight, hook & caption per platform dibuat AI lokal: **{llm}**{vis_note} (gratis)"
                           + (f"<br>{g_sum}" if g_sum else ""))
            else:
                log.append(f"⚠️ Ollama ({llm}) tidak memberi hasil"
                           + (f": {errs[0]}" if errs else "") + " — pakai algoritma bawaan.")
        if len(clips) < n:
            p(0.9, "Menilai momen dengan algoritma...")
            extra = heuristic_highlights(segments, n, mn, mx, audio_energy(video), action, duration, pref)
            for c in extra:
                if len(clips) >= n:
                    break
                if fits(c["start"], c["end"], clips):
                    clips.append(c)
            if not used_llm:
                log.append("Highlight dipilih oleh algoritma skor (hook, reaksi, energi suara"
                           + (", aksi game" if action is not None else "") + ").")
    clips.sort(key=lambda c: c["start"])
    clips = make_series(clips, segments, int(opts.get("series_parts", 1) or 1), mn, mx, duration, bool(manual))
    if any(c.get("of", 1) > 1 for c in clips):
        log.append(f"📺 Seri: {len(set(c['series'] for c in clips))} momen × sampai {max(c['of'] for c in clips)} part")
    if is_game or is_stream:
        tags = game_mode.GAME_TAGS.get(opts.get("game"), game_mode.GAME_TAGS["Lainnya"])
        for c in clips:
            if not c.get("hashtags"):
                c["hashtags"] = auto_hashtags(text_between(segments, c["start"], c["end"]), 2)[:2] + tags

    # --- render ---
    uses_facecam = bool(scene.get("facecam")) and (opts["crop"].startswith("Otomatis")
                                                   or opts["crop"].startswith("Facecam"))
    import effects
    lut_mode = opts.get("lut_mode") or ("custom" if opts.get("lut") else "standar")
    if lut_mode == "custom" and not opts.get("lut"):
        lut_mode = "standar"
    fx_on = (any(opts.get(k) for k in ("fx_color", "fx_zoom", "fx_emoji", "fx_sfx", "fx_bar", "fx_facezoom", "fx_cover"))
             or opts.get("logo") or lut_mode != "standar")
    pct = int(opts.get("lut_strength", 0.8) * 100)
    if lut_mode == "custom":
        log.append(f"🎨 Warna: LUT custom {Path(opts['lut']).name} ({pct}%)")
    mood_notes = []
    loud_db = None
    if has_audio and (opts.get("fx_zoom") or opts.get("fx_facezoom") or opts.get("fx_cover")
                      or opts.get("fx_coldopen")):
        try:
            loud_db = game_mode.loudness_track(FFMPEG, video, cdir, NO_WINDOW)
        except Exception as ex:
            print("Peta kenyaringan gagal:", ex)
    sfx_files = None
    if opts.get("fx_sfx") and has_audio:
        try:
            sfx_files = effects.ensure_sfx()
        except Exception as ex:
            print("Sound effect gagal dibuat:", ex)
    # --- template animasi HyperFrames (intro / outro) ---
    tpl_intro, tpl_outro = bool(opts.get("tpl_intro")), bool(opts.get("tpl_outro"))
    if tpl_intro or tpl_outro:
        import hf_templates
        ok_t, msg_t = hf_templates.status()
        if not ok_t:
            ok_t, msg_t = hf_templates.ensure_installed(prog.sub(0.74, 0.75))
        if ok_t:
            log.append("🎬 Template animasi HyperFrames: "
                       + " + ".join(x for x, on in (("intro judul", tpl_intro), ("outro follow", tpl_outro)) if on))
        else:
            log.append(f"⚠️ Template animasi dilewati: {msg_t}")
            tpl_intro = tpl_outro = False
    fs_ = SUB_SIZES.get(opts["sub_size"], 78)
    emoji_y = {"Bawah": 1920 - 640 - 2 * fs_ - 250, "Tengah": 960 - fs_ - 280,
               "Atas": 380 + fs_ + 40}.get(opts["sub_pos"], 1100)
    outputs, gallery, rows, captions = [], [], [], []
    clip_meta = {}
    p = prog.sub(0.75, 1.0)
    for k, c in enumerate(clips, 1):
        p((k - 1) / max(1, len(clips)), f"Render klip {k}/{len(clips)}...")
        intervals = None
        if opts["remove_silence"] and not is_game and segments:
            intervals = keep_intervals(segments, c["start"], c["end"], quiet=quiet)
            # klip jadi terlalu pendek setelah jeda dibuang -> tambah kalimat berikutnya
            for _ in range(40):
                fl = sum(b - a for a, b in intervals)
                if fl >= mn or manual:
                    break
                nxt = [x for x in segments if x["start"] >= c["end"] - 0.05]
                if not nxt or nxt[0]["end"] - c["start"] > mx * 1.6:
                    break
                c["end"] = nxt[0]["end"]
                intervals = keep_intervals(segments, c["start"], c["end"], quiet=quiet)
            if len(intervals) == 1 and intervals[0] == (0.0, c["end"] - c["start"]):
                intervals = None
        txt = text_between(segments, c["start"], c["end"])
        if not c.get("hashtags"):
            c["hashtags"] = auto_hashtags(txt)
        if not c.get("caption"):
            words = txt.split()
            c["caption"] = (" ".join(words[:28]) + ("..." if len(words) > 28 else "")) or c["title"]
        name = f"{k:02d}_{safe_name(c['title'])}"
        mapper = make_time_mapper(intervals) if intervals else None
        final_len = sum(b - a for a, b in intervals) if intervals else c["end"] - c["start"]
        fx = None
        if fx_on:
            wds = effects.clip_words(segments, c["start"], c["end"], mapper)
            pl = effects.plan(wds, loud_db, c["start"], c["end"], mapper, final_len)
            clip_lut = opts.get("lut") if lut_mode == "custom" else None
            if lut_mode == "otomatis":
                try:
                    br, sat = effects.frame_stats(video, c["start"], c["end"])
                    act = 0.0
                    if action is not None and len(action):
                        a_, b_ = int(c["start"] / 0.5), max(int(c["start"] / 0.5) + 1, int(c["end"] / 0.5))
                        act = float(action[a_:b_].mean()) if a_ < len(action) else 0.0
                    mood, why = effects.detect_mood(txt, br, sat, content, act)
                    if c.get("mood") in CLAUDE_MOOD:
                        mood, why = CLAUDE_MOOD[c["mood"]], ("dibaca Claude" if c.get("by") == "claude"
                                                             else "dibaca AI lokal")
                    clip_lut = effects.preset_lut(mood)
                    mood_notes.append(f"{k}. {effects.MOODS[mood].split(' (')[0]} ({why})")
                except Exception as ex:
                    print("Deteksi suasana gagal:", ex)
            fx = {"color": opts.get("fx_color") and not clip_lut, "bar": opts.get("fx_bar"), "total": final_len,
                  "lut": clip_lut, "lut_strength": opts.get("lut_strength", 0.8)}
            if opts.get("fx_zoom"):
                fx["zoom"] = pl["zoom"]
            if opts.get("fx_facezoom"):
                fx["face_zoom"] = True
                fx["zoom_times"] = pl["zoom"]
            if opts.get("fx_emoji"):
                fx["emoji"] = []
                for t0, t1, emo in pl["emoji"]:
                    png = effects.emoji_png(emo)
                    if png:
                        fx["emoji"].append((t0, t1, png, emoji_y))
            if sfx_files:
                fx["sfx"] = {"whoosh": sfx_files[0], "boom": sfx_files[1],
                             "booms": pl["zoom"][:3] if (opts.get("fx_zoom") or opts.get("fx_facezoom")) else []}
            if opts.get("logo"):
                fx["logo"] = opts["logo"]
        ass = None
        if (opts["subtitles"] and segments) or (opts["hook_title"] and not tpl_intro) or (opts.get("watermark") or "").strip():
            ass = job / f"{name}.ass"
            build_ass(segments, c["start"], c["end"], ass, mapper, opts["subtitles"] and bool(segments),
                      opts["sub_style"], opts["sub_size"], opts["sub_pos"],
                      c["title"] if (opts["hook_title"] and not tpl_intro) else None, total_len=final_len,
                      hook_y=({"1/3": 640, "40%": 768, "1/2": 960}.get(opts.get("facecam_size", "1/3"))
                              if uses_facecam else None), animate=bool(opts.get("fx_anim")),
                      emphasis=bool(opts.get("fx_anim")), watermark=opts.get("watermark") or "")
        out = job / f"{name}.mp4"
        fx = fx or {}
        fx["facecam_size"] = opts.get("facecam_size", "1/3")
        fx["audio_pro"] = bool(opts.get("fx_audio"))
        fx["sharpen"] = bool(opts.get("fx_sharpen"))
        tpl_added = 0.0
        render_clip(video, w, h, has_audio, c, out, opts["crop"], ass, HW["nvenc"], intervals, None, scene, fx)
        if tpl_intro or tpl_outro:
            p((k - 0.5) / max(1, len(clips)), f"Template animasi klip {k}/{len(clips)}...")
            try:
                tpl_added = attach_templates(out, c, opts, tpl_intro, tpl_outro, has_audio,
                                             sfx_files[0] if sfx_files else None, is_game or is_stream)
                final_len += tpl_added
            except Exception as ex:
                print("Template animasi gagal:", ex)
                log.append(f"⚠️ Template klip {k} gagal: {str(ex)[:160]}")
        co_added = 0.0
        if opts.get("fx_coldopen"):
            try:
                base_len = final_len - tpl_added
                pk = c.get("cold_open")
                if pk is not None and not (c["start"] + 1 <= pk <= c["end"] - 0.5):
                    pk = None
                if pk is not None:
                    pk = (mapper(pk - c["start"]) if mapper else pk - c["start"])
                elif fx and (fx.get("zoom_times") or fx.get("zoom")):
                    pk = (fx.get("zoom_times") or fx.get("zoom"))[0]
                elif loud_db is not None and len(loud_db):
                    a_, b_ = int(c["start"] / 0.1), int(c["end"] / 0.1)
                    seg_db = loud_db[a_:b_]
                    if len(seg_db):
                        t_abs = c["start"] + float(seg_db.argmax()) * 0.1
                        pk = mapper(t_abs - c["start"]) if mapper else t_abs - c["start"]
                if pk is None:
                    pk = base_len * 0.6
                pk = min(max(pk, 3.0), base_len - 1.0)
                pk += 1.8 if (tpl_intro and tpl_added >= 1.8) else 0.0
                co_added = cold_open(out, pk, has_audio, HW["nvenc"])
                final_len += co_added
                tpl_added += co_added
            except Exception as ex:
                print("Cold open gagal:", ex)
                log.append(f"⚠️ Cold open klip {k} gagal: {str(ex)[:120]}")
        if opts.get("fx_audio") and has_audio:
            try:
                import pro_algos
                pro_algos.normalize_lufs(FFMPEG, out, run_ffmpeg, -14.0, NO_WINDOW)
            except Exception as ex:
                print("Normalisasi audio gagal:", ex)
        try:
            safezone_preview(out, out.with_name(out.stem + "_safezone.jpg"),
                             at=co_added + (1.8 if tpl_intro and tpl_added - co_added >= 1.8 else 0)
                             + (final_len - tpl_added) * 0.4)
        except Exception as ex:
            print("Pratinjau safe zone gagal:", ex)
        if opts.get("fx_cover"):
            try:
                import cover
                import hf_templates
                base_len = final_len - tpl_added
                peak = None
                if fx and fx.get("zoom_times"):
                    peak = fx["zoom_times"][0]
                elif fx and fx.get("zoom"):
                    peak = fx["zoom"][0]
                elif fx and fx.get("emoji"):
                    peak = fx["emoji"][0][0] + 0.4
                if peak is None:
                    peak = base_len * 0.35
                peak += 1.8 if (tpl_intro and tpl_added - co_added >= 1.8) else 0.0
                peak += co_added
                ttl = c.get("base_title") or c["title"]
                cover.make_cover(FFMPEG, out, out.with_name(out.stem + "_cover.jpg"), ttl,
                                 hf_templates.pick_highlight(ttl), peak,
                                 f"PART {c['part']}" if c.get("of", 1) > 1 else None)
            except Exception as ex:
                print("Cover gagal:", ex)
                log.append(f"⚠️ Cover klip {k} gagal: {str(ex)[:120]}")
        if ass:
            try:
                ass.unlink()
            except Exception:
                pass
        part_note = (f"Part {c['part']}/{c['of']} — " if c.get("of", 1) > 1 else "")
        if c.get("of", 1) > c.get("part", 1):
            part_note_end = f"\n\n👉 Lanjut Part {c['part'] + 1} di video berikutnya"
        else:
            part_note_end = ""
        tags_s = ' '.join(c['hashtags'])
        if c.get("by") in ("claude", "lokal"):
            head = c.get("post_title") or c["title"]
            cap_text = (f"{head}\n\n"
                        f"── TikTok ──\n{part_note}{c['caption']}{part_note_end}\n{tags_s}\n\n"
                        f"── Instagram Reels ──\n{part_note}{c.get('caption_reels') or c['caption']}{part_note_end}\n"
                        f"{tags_s}\n\n"
                        f"── YouTube Shorts (judul) ──\n{(part_note + c.get('title_shorts', head))[:100]} "
                        f"{' '.join(c['hashtags'][:3])}\n\n"
                        f"── Kenapa momen ini dipilih ({'Claude' if c['by'] == 'claude' else 'AI lokal'}, skor {c['score']}) ──\n{c.get('reason', '')}\n")
        else:
            cap_text = f"{c['title']}\n\n{part_note}{c['caption']}{part_note_end}\n\n{tags_s}\n"
        (job / f"{name}.txt").write_text(cap_text, encoding="utf-8")
        captions.append(f"=== {k}. {c['title']} ===\n{cap_text}")
        clip_meta[out.name] = {"title": c["title"], "start": c["start"], "end": c["end"],
                               "f": pref_features(segments, c["start"], c["end"], duration, action),
                               "reason": c.get("reason", ""), "by": c.get("by", "")}
        outputs.append(str(out))
        gallery.append((str(out), f"{k}. {c['title']}"))
        saved = (c["end"] - c["start"]) - final_len
        rows.append([title[:30], k, c["title"], ass_time(c["start"])[:-3], f"{final_len:.0f} dtk"
                     + (f" (-{saved:.0f})" if saved >= 1 else ""), c["score"], " ".join(c["hashtags"][:4])])
    if mood_notes:
        log.append(f"🎨 Warna otomatis ({pct}%): " + " · ".join(mood_notes))
    try:  # ciri tiap klip, untuk belajar dari 👍/👎
        (job / "klip_meta.json").write_text(json.dumps(clip_meta, ensure_ascii=False), encoding="utf-8")
    except Exception as ex:
        print("Gagal menyimpan data klip:", ex)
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

    import gpu_gate  # antrean GPU bersama dengan Suttlefish: tidak render bersamaan
    label = (urls[0] if urls else Path(sources[0][1]).name)[:60]
    ticket = gpu_gate.Ticket("AutoClipper", label)
    wait_cb = lambda msg, sec: progress and progress(0.0, desc=f"{msg} · {int(sec)} dtk")  # noqa: E731
    ticket.acquire(on_wait=wait_cb)
    try:
        if opts.get("ai_mode") in ("Otomatis", "AI lokal (Ollama)") or opts.get("local_vision"):
            gpu_gate.ensure_ollama()  # Ollama harus selalu jalan: nyalakan kalau mati
        # kapasitas: VRAM (Whisper + AI) / RAM / disk / suhu GPU; VRAM menganggur dikosongkan dulu
        _, ticket.notes = gpu_gate.wait_capacity("AutoClipper", 3.5, WORK_DIR, on_wait=wait_cb)
        return _process_sources(sources, opts, progress, ticket)
    finally:
        ticket.release()


def _process_sources(sources, opts, progress, ticket):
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
    for n in getattr(ticket, "notes", None) or []:
        logs.insert(0, n)
    if ticket.waited > 5:
        logs.insert(0, f"⏸ Sempat dijeda {int(ticket.waited)} dtk menunggu aplikasi lain selesai memakai GPU.")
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
    import ui
    return ui.build(sys.modules[__name__])


if __name__ == "__main__":
    print(hardware_summary().replace("**", ""))
    ui = build_ui()
    ui.queue().launch(inbrowser=True, allowed_paths=[str(WORK_DIR)], **getattr(ui, "_ac_launch", {}))
