"""
Auto-update AutoClipper dari GitHub.
Dijalankan otomatis oleh START.bat setiap kali aplikasi dibuka.

- Repo diatur di config.txt (REPO=username/nama-repo, BRANCH=main). Repo harus PUBLIC.
- Folder .venv, hasil, dan file config.txt tidak pernah ditimpa.
- Kalau requirements.txt berubah, komponen baru otomatis dipasang.
- Kalau folder ini adalah clone git (ada .git), cukup 'git pull'.
"""
import io
import os
import sys
import json
import shutil
import hashlib
import zipfile
import subprocess
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CONFIG = APP_DIR / "config.txt"
VERSION_FILE = APP_DIR / ".version"
PROTECTED = {".venv", "hasil", "config.txt", ".version", ".git", "__pycache__"}
UA = {"User-Agent": "AutoClipper-Updater"}


def read_config():
    cfg = {}
    if CONFIG.exists():
        for line in CONFIG.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                k, v = k.strip().upper(), v.strip()
                # abaikan baris contoh (USERNAME) kalau sudah ada REPO yang benar
                if k == "REPO" and "USERNAME" in v.upper() and cfg.get("REPO"):
                    continue
                if k == "REPO" and cfg.get("REPO") and "USERNAME" in cfg["REPO"].upper():
                    cfg[k] = v
                    continue
                cfg[k] = v
    return cfg


def file_hash(p):
    p = Path(p)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def pip_install_requirements():
    print("[update] Komponen berubah, memasang requirements baru...")
    subprocess.call([sys.executable, "-m", "pip", "install", "-q", "-r", str(APP_DIR / "requirements.txt")])


def git_update():
    req_before = file_hash(APP_DIR / "requirements.txt")
    git = shutil.which("git")
    if not git:
        print("[update] Folder git terdeteksi tapi git tidak terpasang - lewati update.")
        return
    print("[update] git pull...")
    subprocess.call([git, "-C", str(APP_DIR), "pull", "--ff-only"])
    if file_hash(APP_DIR / "requirements.txt") != req_before:
        pip_install_requirements()


def zip_update(repo, branch):
    api = f"https://api.github.com/repos/{repo}/commits/{branch}"
    latest = json.loads(http_get(api, timeout=15))["sha"]
    current = VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else ""
    if latest == current:
        print(f"[update] Sudah versi terbaru ({latest[:7]}).")
        return
    print(f"[update] Versi baru ditemukan: {current[:7] or '-'} -> {latest[:7]}. Mengunduh...")
    data = http_get(f"https://codeload.github.com/{repo}/zip/{latest}", timeout=120)
    req_before = file_hash(APP_DIR / "requirements.txt")

    changed = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        root = names[0].split("/", 1)[0] + "/" if names else ""
        for name in names:
            rel = name[len(root):] if name.startswith(root) else name
            if not rel or rel.split("/", 1)[0] in PROTECTED:
                continue
            content = z.read(name)
            # START.bat sedang berjalan -> jangan ditimpa langsung; dipasang saat START.bat dibuka lagi
            target = APP_DIR / ("START.bat.new" if rel == "START.bat" else rel)
            existing = APP_DIR / rel
            if existing.exists() and existing.read_bytes() == content:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            changed += 1

    VERSION_FILE.write_text(latest)
    print(f"[update] Selesai, {changed} file diperbarui.")
    if file_hash(APP_DIR / "requirements.txt") != req_before:
        pip_install_requirements()


def main():
    cfg = read_config()
    if cfg.get("AUTO_UPDATE", "ya").lower() in ("tidak", "no", "false", "0"):
        print("[update] Auto-update dimatikan di config.txt.")
        return
    if (APP_DIR / ".git").exists():
        git_update()
        return
    repo = cfg.get("REPO", "").strip().strip("/")
    if repo.startswith("https://github.com/"):
        repo = repo[len("https://github.com/"):]
    repo = repo.removesuffix(".git")
    if not repo or "USERNAME" in repo.upper() or "/" not in repo:
        print("[update] REPO belum diisi di config.txt - lewati update.")
        return
    try:
        zip_update(repo, cfg.get("BRANCH", "main") or "main")
    except Exception as e:
        print(f"[update] Tidak bisa cek update ({e}). Lanjut pakai versi sekarang.")


if __name__ == "__main__":
    main()
