"""
Antrean tersimpan AutoClipper: pekerjaan yang terputus (aplikasi ditutup, PC restart, update) dilanjutkan
otomatis saat AutoClipper dibuka lagi.

- Setiap kali "Buat Klip" ditekan, pekerjaannya dicatat di hasil/_antrean/antrean.json (link, file, pengaturan).
- File upload disalin/di-hardlink ke hasil/_antrean/<id>/ karena file sementara Gradio bisa hilang.
- Selesai -> dihapus dari antrean. Gagal -> ditandai gagal (tidak diulang terus-menerus).
- Saat aplikasi dibuka: pekerjaan yang belum selesai dijalankan lagi di latar belakang satu per satu.
  Unduhan video & transkrip sudah di-cache, jadi bagian yang sudah dikerjakan tidak diulang dari nol.
"""
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DIR = APP_DIR / "hasil" / "_antrean"
FILE = DIR / "antrean.json"
MAX_TRIES = 2
_lock = threading.Lock()
STATE = {"running": None, "msg": "", "done": [], "failed": []}


def _load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save(items):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def _keep_file(src, dst_dir):
    src = Path(src)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    if dst.exists():
        return str(dst)
    try:
        os.link(src, dst)  # instan, tanpa makan ruang disk (drive yang sama)
    except Exception:
        shutil.copy2(src, dst)
    return str(dst)


def add(urls_text, upload, opts):
    """Catat pekerjaan baru. Kembalikan (id, urls_text, daftar file tersimpan)."""
    jid = time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:4]
    ups = upload if isinstance(upload, list) else ([upload] if upload else [])
    files = []
    for u in ups:
        p = u if isinstance(u, str) else getattr(u, "name", None)
        if p and Path(p).exists():
            try:
                files.append(_keep_file(p, DIR / jid))
            except Exception:
                files.append(str(p))
    item = {"id": jid, "urls": urls_text or "", "files": files, "opts": _jsonable(opts), "status": "berjalan",
            "pid": os.getpid(), "tries": 1, "created": time.time(), "error": ""}
    with _lock:
        items = _load()
        items.append(item)
        _save(items)
    return jid, urls_text or "", files


def _jsonable(o):
    try:
        json.dumps(o)
        return o
    except Exception:
        return {k: (v if isinstance(v, (str, int, float, bool, type(None), list, dict)) else str(v)) for k, v in o.items()}


def finish(jid, ok=True, error=""):
    with _lock:
        items = _load()
        rest = []
        for it in items:
            if it["id"] != jid:
                rest.append(it)
            elif not ok:
                it.update(status="gagal", error=str(error)[:300])
                rest.append(it)
        _save(rest)
    if ok:
        shutil.rmtree(DIR / jid, ignore_errors=True)


def pending():
    """Pekerjaan dari sesi sebelumnya yang belum selesai (bukan milik proses ini)."""
    me = os.getpid()
    return [it for it in _load() if it.get("status") == "berjalan" and it.get("pid") != me]


def clear_failed():
    with _lock:
        items = _load()
        for it in items:
            if it.get("status") == "gagal":
                shutil.rmtree(DIR / it["id"], ignore_errors=True)
        _save([it for it in items if it.get("status") != "gagal"])


def resume_all(process_fn):
    """Jalankan ulang pekerjaan yang terputus di latar belakang (satu per satu)."""
    todo = pending()
    if not todo:
        return 0

    def worker():
        for it in todo:
            with _lock:
                items = _load()
                cur = next((x for x in items if x["id"] == it["id"]), None)
                if not cur:
                    continue
                if cur.get("tries", 1) >= MAX_TRIES + 1:
                    cur.update(status="gagal", error="sudah dicoba ulang berkali-kali")
                    _save(items)
                    STATE["failed"].append(it["id"])
                    continue
                cur.update(pid=os.getpid(), tries=cur.get("tries", 1) + 1)
                _save(items)
            files = [f for f in it.get("files", []) if Path(f).exists()]
            if not it.get("urls", "").strip() and not files:
                finish(it["id"], ok=False, error="file video sementara sudah hilang - upload ulang")
                STATE["failed"].append(it["id"])
                continue
            label = (it.get("urls", "").strip().splitlines() or [Path(files[0]).name])[0][:60]
            STATE["running"] = label
            STATE["msg"] = f"🔁 Melanjutkan antrean yang terputus: {label}"

            def prog(v, desc=""):
                STATE["msg"] = f"🔁 Melanjutkan: {label} · {int(float(v or 0) * 100)}% · {desc}"
            try:
                _, _, _, log = process_fn(it.get("urls", ""), files or None, it["opts"], prog)
                finish(it["id"], ok=True)
                STATE["done"].append(label)
            except Exception as e:
                finish(it["id"], ok=False, error=str(e))
                STATE["failed"].append(label)
            STATE["running"] = None
        STATE["msg"] = ""

    threading.Thread(target=worker, daemon=True, name="antrean-lanjut").start()
    return len(todo)


def status_md():
    lines = []
    if STATE["msg"]:
        lines.append(STATE["msg"])
    if STATE["done"]:
        lines.append(f"✅ Antrean terputus yang sudah dilanjutkan & selesai: {', '.join(STATE['done'][-5:])} "
                     "(hasilnya ada di 📂 folder hasil)")
    failed = [it for it in _load() if it.get("status") == "gagal"]
    if failed:
        lines.append("⚠️ Gagal dilanjutkan: " + "; ".join(f"{(it.get('urls') or 'file').splitlines()[0][:40]} — {it.get('error', '')[:80]}"
                                                         for it in failed[-3:]))
    return "\n\n".join(lines)
