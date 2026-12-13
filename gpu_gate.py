"""
Antrean GPU bersama (AutoClipper <-> Suttlefish).

Kedua aplikasi memakai GPU yang sama (Whisper, Ollama, NVENC, ComfyUI). Kalau render bersamaan, VRAM 8 GB penuh,
semuanya melambat atau gagal. Modul ini membuat satu "kunci" bersama di komputer:
- aplikasi yang mau render mengambil kunci dulu;
- kalau kunci dipegang aplikasi lain, pekerjaan DIJEDA otomatis dan lanjut sendiri begitu yang lain selesai;
- kunci diperbarui tiap 10 detik (detak); kalau aplikasi pemegang ditutup paksa / crash, kunci dianggap basi
  setelah 60 detik dan otomatis diambil alih.
File kunci: %LOCALAPPDATA%\\GpuAntrean\\gpu.lock  (salinan file ini identik di kedua aplikasi)
"""
import json
import os
import socket
import threading
import time
import uuid
from pathlib import Path

DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "GpuAntrean"
LOCK = DIR / "gpu.lock"
PAUSE = DIR / "jeda_semua.flag"  # opsional: kalau file ini ada, kedua app tidak memulai render baru
HEARTBEAT = 10
STALE = 60
POLL = 3


def _read():
    try:
        return json.loads(LOCK.read_text(encoding="utf-8"))
    except Exception:
        return None


def holder():
    """Info pemegang kunci yang masih hidup, atau None."""
    info = _read()
    if not info:
        return None
    try:
        age = time.time() - LOCK.stat().st_mtime
    except FileNotFoundError:
        return None
    if age > STALE:
        return None
    return info


def status_text():
    h = holder()
    if not h:
        return "GPU bebas"
    mins = int((time.time() - float(h.get("since", time.time()))) // 60)
    return f"GPU dipakai {h.get('app', '?')} ({h.get('job', '')}) sejak {mins} menit lalu"


class Ticket:
    def __init__(self, app, job):
        self.app, self.job = app, job
        self.token = uuid.uuid4().hex
        self._stop = threading.Event()
        self._thread = None
        self.waited = 0.0

    # -- kunci --
    def _try_take(self):
        DIR.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"app": self.app, "job": self.job[:80], "token": self.token, "pid": os.getpid(),
                           "host": socket.gethostname(), "since": time.time()})
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            info = _read()
            if info and info.get("token") == self.token:
                return True
            try:
                age = time.time() - LOCK.stat().st_mtime
            except FileNotFoundError:
                return False
            if info and info.get("app") == self.app and info.get("pid") == os.getpid():
                return False  # pekerjaan lain dari app ini sendiri: tunggu juga (antre)
            if age > STALE:  # pemegang lama crash / ditutup paksa
                try:
                    os.replace(str(LOCK), str(LOCK) + ".basi")
                except OSError:
                    pass
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        return True

    def _beat(self):
        while not self._stop.wait(HEARTBEAT):
            info = _read()
            if not info or info.get("token") != self.token:
                return
            try:
                os.utime(LOCK, None)
            except OSError:
                return

    def _started(self):
        self._thread = threading.Thread(target=self._beat, daemon=True)
        self._thread.start()

    def release(self):
        self._stop.set()
        info = _read()
        if info and info.get("token") == self.token:
            try:
                LOCK.unlink()
            except OSError:
                pass

    def _wait_msg(self):
        if PAUSE.exists():
            return "⏸ Dijeda manual (hapus jeda di aplikasi untuk lanjut)"
        h = _read() or {}
        job = f" ({h['job']})" if h.get("job") else ""
        return f"⏸ Dijeda: menunggu {h.get('app', 'aplikasi lain')} selesai memakai GPU{job}"

    # -- sinkron (AutoClipper) --
    def acquire(self, on_wait=None, cancelled=None):
        t0 = time.time()
        last = 0.0
        while PAUSE.exists() or not self._try_take():
            if cancelled and cancelled():
                raise RuntimeError("Dibatalkan saat menunggu GPU")
            if on_wait and time.time() - last > 5:
                on_wait(self._wait_msg(), time.time() - t0)
                last = time.time()
            time.sleep(POLL)
        self.waited = time.time() - t0
        self._started()
        return self

    # -- async (Suttlefish) --
    async def acquire_async(self, on_wait=None):
        import asyncio
        t0 = time.time()
        last = 0.0
        while PAUSE.exists() or not self._try_take():
            if on_wait and time.time() - last > 5:
                on_wait(self._wait_msg(), time.time() - t0)
                last = time.time()
            await asyncio.sleep(POLL)
        self.waited = time.time() - t0
        self._started()
        return self

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


def set_manual_pause(on: bool):
    DIR.mkdir(parents=True, exist_ok=True)
    if on:
        PAUSE.write_text(str(time.time()), encoding="utf-8")
    else:
        try:
            PAUSE.unlink()
        except FileNotFoundError:
            pass
    return PAUSE.exists()


def manual_pause():
    return PAUSE.exists()
