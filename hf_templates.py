"""
Template animasi (intro & outro) dengan HyperFrames - https://github.com/heygen-com/hyperframes
(Apache-2.0). Template ada di folder templates/ (HTML + GSAP) dan diisi otomatis:
judul klip, kata yang disorot, nama akun, logo.

HyperFrames dipasang sekali ke folder .hf (butuh Node.js >= 22.19) beserta Chrome untuk render.
Kalau tidak tersedia / gagal, klip tetap dibuat tanpa intro/outro.
"""
import os
import re
import json
import uuid
import shutil
import subprocess
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
TPL_DIR = APP_DIR / "templates"
HF_DIR = APP_DIR / ".hf"
WORK = APP_DIR / "efek" / "hf_work"
HF_VERSION = "0.10.40"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
MIN_NODE = (22, 19)


def _which(name):
    p = shutil.which(name)
    if p:
        return p
    if os.name == "nt":  # Node baru dipasang -> PATH jendela ini belum diperbarui
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
            for cand in (Path(base) / "nodejs" / name, Path(base) / "nodejs" / f"{name}.exe",
                         Path(base) / "nodejs" / f"{name}.cmd"):
                if cand.exists():
                    return str(cand)
    return None


def node_version():
    node = _which("node")
    if not node:
        return None, None
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20,
                             creationflags=NO_WINDOW).stdout.strip()
        m = re.match(r"v(\d+)\.(\d+)", out)
        return node, (int(m.group(1)), int(m.group(2))) if m else None
    except Exception:
        return node, None


def entry():
    return HF_DIR / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"


def _env(ffmpeg=None):
    env = dict(os.environ)
    env["HYPERFRAMES_NO_TELEMETRY"] = "1"
    env["DO_NOT_TRACK"] = "1"
    env["HYPERFRAMES_SKIP_SKILLS"] = "1"
    if ffmpeg:
        env["HYPERFRAMES_FFMPEG_PATH"] = str(ffmpeg)
    node = _which("node")
    if node:  # pastikan npm/npx menemukan node yang sama
        env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
    return env


def status():
    """(siap?, pesan)"""
    node, ver = node_version()
    if not node:
        return False, "Node.js belum terpasang (jalankan START.bat untuk memasang otomatis)"
    if ver and ver < MIN_NODE:
        return False, f"Node.js v{ver[0]}.{ver[1]} terlalu lama (butuh v22.19+). Perbarui dari nodejs.org"
    if not entry().exists():
        return False, "HyperFrames belum terpasang (dipasang otomatis saat pertama dipakai, ±2-5 menit)"
    return True, "siap"


def ensure_installed(progress=None):
    """Pasang HyperFrames + Chrome render ke folder .hf (sekali saja). Kembalikan (ok, pesan)."""
    ok, msg = status()
    if ok:
        return True, msg
    node, ver = node_version()
    if not node or (ver and ver < MIN_NODE):
        return False, msg
    npm = _which("npm")
    if not npm:
        return False, "npm tidak ditemukan (pasang ulang Node.js dari nodejs.org)"
    HF_DIR.mkdir(exist_ok=True)
    if not (HF_DIR / "package.json").exists():
        (HF_DIR / "package.json").write_text('{"name":"autoclipper-hf","private":true}', encoding="utf-8")
    if progress:
        progress(0.1, "Memasang HyperFrames (sekali saja, ±1-3 menit)...")
    p = subprocess.run([npm, "install", f"hyperframes@{HF_VERSION}", "--no-audit", "--no-fund",
                        "--loglevel", "error"], cwd=str(HF_DIR), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=1200, env=_env(), creationflags=NO_WINDOW)
    if p.returncode != 0 or not entry().exists():
        return False, "Gagal memasang HyperFrames: " + (p.stderr or p.stdout)[-300:]
    if progress:
        progress(0.6, "Mengunduh Chrome untuk render template (sekali saja)...")
    p = subprocess.run([node, str(entry()), "browser", "ensure"], cwd=str(HF_DIR), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=1800, env=_env(),
                       creationflags=NO_WINDOW)
    if p.returncode != 0:
        return False, "Gagal menyiapkan Chrome untuk HyperFrames: " + (p.stderr or p.stdout)[-300:]
    return True, "siap"


def render(name, variables, out_path, bg=None, logo=None, ffmpeg=None, timeout=600):
    """Render templates/<name> menjadi MP4 1080x1920."""
    node, _ = node_version()
    src = TPL_DIR / name
    work = WORK / f"{name}_{uuid.uuid4().hex[:8]}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy(src / "index.html", work / "index.html")
        shutil.copy(TPL_DIR / "_shared" / "gsap.min.js", work / "gsap.min.js")
        for extra in src.iterdir():  # aset tambahan milik template (jika ada)
            if extra.name not in ("index.html",) and extra.is_file():
                shutil.copy(extra, work / extra.name)
        if bg:
            shutil.copy(bg, work / "bg.jpg")
        if logo:
            shutil.copy(logo, work / "logo.png")
        vars_file = work / "vars.json"
        vars_file.write_text(json.dumps(variables, ensure_ascii=False), encoding="utf-8")
        cmd = [node, str(entry()), "render", str(work), "-o", str(out_path), "--variables-file", str(vars_file),
               "--quiet", "--workers", "2"]
        p = subprocess.run(cmd, cwd=str(work), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=_env(ffmpeg), creationflags=NO_WINDOW)
        if p.returncode != 0 or not Path(out_path).exists():
            raise RuntimeError("HyperFrames gagal render " + name + ": " + (p.stderr or p.stdout)[-400:])
        return out_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def pick_highlight(title):
    """Kata yang paling 'menjual' di judul untuk diberi kotak warna."""
    import effects
    words = [w for w in re.findall(r"[\w']+", title, flags=re.UNICODE)]
    for w in words:
        if effects.EMPHASIS.search(w.lower()):
            return w
    long = sorted((w for w in words if len(w) >= 4), key=len, reverse=True)
    return long[0] if long else (words[0] if words else "")


def attach(clip, intro, outro, out_path, run_ffmpeg, ffmpeg, use_nvenc=False, has_audio=True, whoosh=None):
    """Gabungkan intro + klip + outro (diseragamkan 30 fps, 1080x1920, audio stereo 44.1 kHz)."""
    from_clip = Path(clip)
    parts = [p for p in (intro, str(from_clip), outro) if p]
    has_audio = has_audio and "Audio:" in subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(from_clip)], capture_output=True, text=True, encoding="utf-8",
        errors="replace", creationflags=NO_WINDOW).stderr
    args, graph, cat = [], "", ""
    for i, p in enumerate(parts):
        args += ["-i", str(p)]
    norm = "fps=30,scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p"
    wi = None
    if whoosh and intro:
        args += ["-i", str(whoosh)]
        wi = len(parts)
    for i, p in enumerate(parts):
        graph += f"[{i}:v]{norm}[v{i}];"
        is_clip = str(p) == str(from_clip)
        if is_clip and has_audio:
            graph += f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[a{i}];"
        elif i == 0 and wi is not None:  # bunyi "whoosh" di intro
            graph += (f"[{wi}:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.6,apad,"
                      f"atrim=0:{_dur(p, ffmpeg):.3f}[a{i}];")
        else:
            graph += (f"anullsrc=r=44100:cl=stereo,atrim=0:{_dur(p, ffmpeg):.3f}[a{i}];")
        cat += f"[v{i}][a{i}]"
    graph += f"{cat}concat=n={len(parts)}:v=1:a=1[v][a]"
    enc = (["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-b:v", "0"] if use_nvenc
           else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"])
    base = args + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "160k",
                   "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    try:
        run_ffmpeg(base + enc + [str(out_path)])
    except RuntimeError:
        if not use_nvenc:
            raise
        run_ffmpeg(base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"] + [str(out_path)])
    return out_path


def _dur(path, ffmpeg):
    p = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 2.0


def frame(video, out_jpg, ffmpeg, at_end=False):
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    args += (["-sseof", "-0.12"] if at_end else ["-ss", "0.04"])
    args += ["-i", str(video), "-frames:v", "1", "-q:v", "2", str(out_jpg)]
    subprocess.run(args, capture_output=True, creationflags=NO_WINDOW)
    return out_jpg if Path(out_jpg).exists() else None
