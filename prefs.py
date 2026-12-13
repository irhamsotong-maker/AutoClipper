"""
AutoClipper belajar selera Anda dari tombol 👍 / 👎 di kartu klip.

Setiap klip punya "ciri" (durasi, suasana horor/lucu/aksi, banyaknya teriakan/hook, kepadatan bicara,
ramainya gameplay, posisi di video). Dari penilaian Anda, dihitung bobot tiap ciri (regresi ridge kecil).
Bobot itu menambah/mengurangi skor kandidat klip berikutnya, jadi pilihan otomatis makin mirip selera Anda.
Semua tersimpan di komputer Anda: efek/preferensi.json
"""
import re
import json
import time
from pathlib import Path

import numpy as np

APP_DIR = Path(__file__).resolve().parent
STORE = APP_DIR / "efek" / "preferensi.json"

FEATURES = ["durasi", "horor", "lucu", "aksi", "hype", "bicara", "ramai", "posisi"]
LABELS = {
    "durasi": ("klip panjang", "klip pendek"),
    "horor": ("momen horor/seram", "bukan momen seram"),
    "lucu": ("momen lucu", "bukan momen lucu"),
    "aksi": ("momen aksi/fight", "bukan momen aksi"),
    "hype": ("banyak teriakan/hook", "yang lebih tenang"),
    "bicara": ("banyak omongan", "sedikit omongan"),
    "ramai": ("gameplay ramai", "gameplay tenang"),
    "posisi": ("bagian akhir video", "bagian awal video"),
}
MIN_RATINGS = 4


def features(segments, start, end, duration=0.0, action=None, hook_words=()):
    """Ciri sebuah rentang klip (semua kira-kira 0..1)."""
    import effects
    segs = [s for s in segments if s["end"] > start and s["start"] < end]
    text = " ".join(s["text"] for s in segs)
    low = text.lower()
    L = max(1.0, end - start)
    words = sum(len(s.get("words") or []) or len(s["text"].split()) for s in segs)
    hits = {m: len(re.findall(p, low)) for m, p in effects.MOOD_WORDS.items()}
    hype = text.count("!") + text.count("?") + sum(low.count(h) for h in hook_words)
    ramai = 0.0
    if action is not None and len(action):
        a, b = int(start / 0.5), max(int(start / 0.5) + 1, int(end / 0.5))
        if a < len(action):
            ramai = float(np.clip((float(np.mean(action[a:b])) + 1.0) / 3.0, 0, 1))
    return {
        "durasi": float(min(1.0, L / 90.0)),
        "horor": float(min(1.0, hits["horor"] / 3.0)),
        "lucu": float(min(1.0, hits["lucu"] / 3.0)),
        "aksi": float(min(1.0, hits["aksi"] / 3.0)),
        "hype": float(min(1.0, hype / max(1.0, L / 8.0))),
        "bicara": float(min(1.0, words / L / 3.5)),
        "ramai": ramai,
        "posisi": float(min(1.0, start / duration)) if duration else 0.5,
    }


def _load():
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except Exception:
        return {"ratings": []}


def _save(d):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def rate(clip_path, rating):
    """Simpan penilaian (+1 suka, -1 tidak suka, 0 batal) untuk klip yang sudah dibuat."""
    clip_path = str(clip_path)
    meta_file = Path(clip_path).parent / "klip_meta.json"
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8")).get(Path(clip_path).name)
    except Exception:
        meta = None
    if not meta:
        raise ValueError("Data klip tidak ditemukan (klip dari versi lama?)")
    d = _load()
    d["ratings"] = [r for r in d["ratings"] if r.get("id") != clip_path]
    if rating:
        d["ratings"].append({"id": clip_path, "r": 1 if rating > 0 else -1, "f": meta["f"],
                             "title": meta.get("title", ""), "t": int(time.time())})
    d["ratings"] = d["ratings"][-500:]
    _save(d)
    return summary()


def reset():
    _save({"ratings": []})


class Model:
    """Bobot selera. bonus(f) ~ -1..1 (positif = mirip klip yang Anda suka)."""

    def __init__(self):
        rs = _load()["ratings"]
        self.n = len(rs)
        self.ok = False
        if self.n < MIN_RATINGS or len({r["r"] for r in rs}) < 2:
            return
        X = np.array([[r["f"].get(k, 0.0) for k in FEATURES] for r in rs], dtype=float)
        y = np.array([r["r"] for r in rs], dtype=float)
        # penilaian terbaru sedikit lebih berbobot
        wts = np.linspace(0.6, 1.0, len(y))
        self.mu = X.mean(axis=0)
        Xc = X - self.mu
        W = np.diag(wts)
        lam = 1.0
        self.w = np.linalg.solve(Xc.T @ W @ Xc + lam * np.eye(len(FEATURES)), Xc.T @ W @ (y - np.average(y, weights=wts)))
        self.ok = True
        self.strength = min(1.0, self.n / 20.0)

    def bonus(self, f):
        if not self.ok:
            return 0.0
        x = np.array([f.get(k, 0.0) for k in FEATURES]) - self.mu
        return float(np.clip(x @ self.w, -1.0, 1.0)) * self.strength


def summary():
    m = Model()
    d = _load()["ratings"]
    likes = sum(1 for r in d if r["r"] > 0)
    dislikes = len(d) - likes
    if not d:
        return "🧠 **Belajar selera:** beri 👍 / 👎 di kartu klip, AutoClipper akan menyesuaikan pilihannya."
    head = f"🧠 **Selera Anda:** {len(d)} penilaian (👍 {likes} · 👎 {dislikes})"
    if not m.ok:
        need = max(0, MIN_RATINGS - len(d))
        extra = f"butuh {need} penilaian lagi" if need else "butuh minimal satu 👍 dan satu 👎"
        return f"{head} — {extra} sebelum mulai dipakai."
    order = np.argsort(-np.abs(m.w))
    traits = []
    for i in order[:3]:
        if abs(m.w[i]) < 0.15:
            continue
        pos, neg = LABELS[FEATURES[i]]
        traits.append(pos if m.w[i] > 0 else neg)
    t = ", ".join(traits) if traits else "belum ada pola yang jelas"
    return f"{head} · Anda cenderung suka: **{t}** · pengaruh {int(m.strength * 100)}%"
