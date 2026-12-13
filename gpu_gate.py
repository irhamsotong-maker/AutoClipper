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


# =====================================================================================================
# Kapasitas: VRAM / RAM / disk / suhu GPU sebelum render, + Ollama selalu hidup.
# Ollama TIDAK pernah dimatikan: yang dilepas hanya model yang sedang menganggur di VRAM (keep_alive=0);
# Ollama tetap berjalan dan memuat model lagi otomatis saat dipakai.
# =====================================================================================================
import shutil
import subprocess
import urllib.request

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
OLLAMA_URL = os.environ.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")
COMFY_URLS = ("http://127.0.0.1:8188", "http://127.0.0.1:8000", "http://127.0.0.1:8189")
MIN_RAM_GB = 4.0
DISK_WARN_GB = 10.0
DISK_STOP_GB = 5.0
HOT_C = 85
COOL_C = 80
MAX_WAIT = 600  # dtk: setelah ini tetap dicoba (tidak macet selamanya)


def _http(url, data=None, timeout=4):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    try:
        return json.loads(raw or b"{}")
    except Exception:
        return {}


def gpu_info():
    """{'total':GB,'used':GB,'free':GB,'temp':C} atau None (tanpa GPU NVIDIA)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "--query-gpu=memory.total,memory.used,temperature.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=8, creationflags=NO_WINDOW)
        tot, used, temp = [float(x) for x in p.stdout.strip().splitlines()[0].split(",")[:3]]
        return {"total": tot / 1024, "used": used / 1024, "free": (tot - used) / 1024, "temp": temp}
    except Exception:
        return None


def ram_free_gb():
    try:
        import psutil
        return psutil.virtual_memory().available / 1e9
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullAvailPhys / 1e9
        except Exception:
            return None
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemAvailable"):
                return int(ln.split()[1]) * 1024 / 1e9
    except Exception:
        return None


def disk_free_gb(path):
    try:
        return shutil.disk_usage(str(path)).free / 1e9
    except Exception:
        return None


# ---------------- Ollama: selalu hidup ----------------
def ollama_alive():
    try:
        _http(OLLAMA_URL + "/api/version", timeout=2)
        return True
    except Exception:
        return False


def ensure_ollama(wait_s=25):
    """Pastikan Ollama berjalan; kalau mati, nyalakan (aplikasi Ollama / `ollama serve`). True kalau hidup."""
    if ollama_alive():
        return True
    cands = []
    if os.name == "nt":
        la = os.environ.get("LOCALAPPDATA", "")
        cands.append([os.path.join(la, "Programs", "Ollama", "ollama app.exe")])
    exe = shutil.which("ollama")
    if exe:
        cands.append([exe, "serve"])
    for cmd in cands:
        if not os.path.exists(cmd[0]):
            continue
        try:
            flags = NO_WINDOW | (0x00000008 if os.name == "nt" else 0)  # DETACHED_PROCESS
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             creationflags=flags, close_fds=True)
        except Exception:
            continue
        t0 = time.time()
        while time.time() - t0 < wait_s:
            time.sleep(1)
            if ollama_alive():
                return True
    return ollama_alive()


def ollama_unload_idle():
    """Lepas model Ollama dari VRAM (Ollama tetap jalan). Kembalikan nama model yang dilepas."""
    out = []
    try:
        for m in _http(OLLAMA_URL + "/api/ps").get("models", []):
            name = m.get("name") or m.get("model")
            if name:
                try:
                    _http(OLLAMA_URL + "/api/generate", {"model": name, "keep_alive": 0}, timeout=15)
                    out.append(name)
                except Exception:
                    pass
    except Exception:
        pass
    return out


def comfy_free():
    """Minta ComfyUI melepas model dari VRAM - hanya kalau antreannya kosong (tidak mengganggu render)."""
    for base in COMFY_URLS:
        try:
            q = _http(base + "/queue", timeout=2)
        except Exception:
            continue
        if "queue_running" not in q:
            continue
        if q.get("queue_running") or q.get("queue_pending"):
            return False
        try:
            _http(base + "/free", {"unload_models": True, "free_memory": True}, timeout=10)
            return True
        except Exception:
            return False
    return False


def check(need_vram_gb=0.0, disk_path=None):
    """(ok, alasan, peringatan). ok=False -> sebaiknya tunggu."""
    warn = []
    if disk_path is not None:
        d = disk_free_gb(disk_path)
        if d is not None and d < DISK_STOP_GB:
            raise RuntimeError(f"Disk hampir penuh: tinggal {d:.1f} GB (butuh minimal {DISK_STOP_GB:.0f} GB). "
                               "Hapus hasil lama / cache dulu.")
        if d is not None and d < DISK_WARN_GB:
            warn.append(f"⚠️ Disk tinggal {d:.1f} GB")
    r = ram_free_gb()
    if r is not None and r < MIN_RAM_GB:
        return False, f"RAM kosong tinggal {r:.1f} GB (butuh {MIN_RAM_GB:.0f} GB)", warn
    g = gpu_info()
    if g:
        if g["temp"] >= HOT_C:
            return False, f"GPU panas {g['temp']:.0f}°C, menunggu dingin", warn
        if need_vram_gb and g["free"] < need_vram_gb:
            return False, f"VRAM kosong tinggal {g['free']:.1f} GB (butuh {need_vram_gb:.0f} GB)", warn
    return True, "", warn


def _other_app_busy(me):
    h = holder()
    return bool(h and h.get("app") != me)


def _free_for(me, need_vram_gb, free_comfy=True):
    """Kosongkan VRAM yang menganggur bertahap (Ollama dulu, ComfyUI hanya kalau masih kurang),
    tanpa mengganggu aplikasi lain yang sedang render."""
    if _other_app_busy(me):
        return []
    done = []
    m = ollama_unload_idle()
    if m:
        done.append(f"model Ollama {', '.join(m)} (Ollama tetap jalan)")
        time.sleep(2)
    g = gpu_info()
    if free_comfy and (not g or g["free"] < need_vram_gb) and comfy_free():
        done.append("model ComfyUI yang menganggur")
    return done


def wait_capacity(me, need_vram_gb, disk_path=None, on_wait=None, free_comfy=True, max_wait=MAX_WAIT):
    """Tunggu sampai kapasitas cukup (kosongkan VRAM menganggur dulu). Kembalikan (ok, catatan).
    Setelah max_wait tetap lanjut (ok=False) supaya tidak macet selamanya."""
    t0 = time.time()
    freed = False
    last = 0.0
    notes = []
    while True:
        ok, why, warn = check(need_vram_gb, disk_path)
        if ok:
            return True, notes + warn
        if not freed and ("VRAM" in why):
            got = _free_for(me, need_vram_gb, free_comfy)
            freed = True
            if got:
                notes.append("🧹 VRAM dikosongkan: " + "; ".join(got))
                time.sleep(1)
                continue
        if time.time() - t0 > max_wait:
            return False, notes + warn + [f"⚠️ {why} - tetap dicoba setelah menunggu {int(max_wait // 60)} menit"]
        if on_wait and time.time() - last > 5:
            on_wait(f"⏸ Dijeda: {why}", time.time() - t0)
            last = time.time()
        if "panas" in why:
            time.sleep(10)
        else:
            time.sleep(POLL)
        if freed and time.time() - t0 > 60:
            freed = False  # coba kosongkan lagi sesekali


async def wait_capacity_async(me, need_vram_gb, disk_path=None, on_wait=None, free_comfy=True, max_wait=MAX_WAIT):
    import asyncio
    return await asyncio.to_thread(wait_capacity, me, need_vram_gb, disk_path, on_wait, free_comfy, max_wait)


def capacity_text():
    parts = []
    g = gpu_info()
    if g:
        parts.append(f"VRAM kosong {g['free']:.1f}/{g['total']:.0f} GB · {g['temp']:.0f}°C")
    r = ram_free_gb()
    if r is not None:
        parts.append(f"RAM kosong {r:.0f} GB")
    parts.append("Ollama aktif" if ollama_alive() else "Ollama mati")
    return " · ".join(parts)
