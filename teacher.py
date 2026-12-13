"""
"Guru Claude": AI lokal belajar dari pilihan Claude API.

Setiap kali mode Claude dipakai, disimpan (lokal, di folder efek/):
- ciri klip yang DIPILIH Claude (+1) dan kandidat lain yang TIDAK dipilih (-1)
  -> model kecil (ridge) yang dipakai AI lokal & algoritma untuk mengurutkan momen seperti Claude
- contoh gaya tulisan Claude (hook, judul, caption per platform, alasan)
  -> diselipkan sebagai contoh di prompt AI lokal (few-shot) supaya gayanya mirip
- dataset lengkap (transkrip -> jawaban Claude) di guru_dataset.jsonl
  -> bisa dipakai untuk fine-tune (LoRA) model lokal di masa depan
Tidak ada yang dikirim ke internet.
"""
import json
import time
from pathlib import Path

import numpy as np

from prefs import FEATURES

APP_DIR = Path(__file__).resolve().parent
STORE = APP_DIR / "efek" / "guru.json"
DATASET = APP_DIR / "efek" / "guru_dataset.jsonl"
MIN_POS = 4
MAX_SAMPLES = 3000
MAX_EXAMPLES = 80


def _load():
    try:
        d = json.loads(STORE.read_text(encoding="utf-8"))
        d.setdefault("samples", [])
        d.setdefault("examples", [])
        return d
    except Exception:
        return {"samples": [], "examples": []}


def _save(d):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STORE)


def learn(chosen, rejected, examples, content="", dataset=None):
    """chosen/rejected: list dict fitur; examples: list dict gaya tulisan Claude."""
    d = _load()
    now = int(time.time())
    d["samples"] += [{"f": f, "y": 1, "t": now} for f in chosen] + [{"f": f, "y": -1, "t": now} for f in rejected]
    d["samples"] = d["samples"][-MAX_SAMPLES:]
    for e in examples:
        e = dict(e, content=content, t=now)
        d["examples"].append(e)
    d["examples"] = d["examples"][-MAX_EXAMPLES:]
    _save(d)
    if dataset:
        try:
            with DATASET.open("a", encoding="utf-8") as fh:
                for row in dataset:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception as ex:
            print("Dataset guru gagal disimpan:", ex)


def reset():
    for p in (STORE, DATASET):
        try:
            p.unlink()
        except FileNotFoundError:
            pass


class Model:
    """bonus(f) ~ -1..1: positif = mirip momen yang biasanya dipilih Claude."""

    def __init__(self):
        ss = _load()["samples"]
        self.n_pos = sum(1 for s in ss if s["y"] > 0)
        self.ok = False
        if self.n_pos < MIN_POS or len(ss) - self.n_pos < MIN_POS:
            return
        X = np.array([[s["f"].get(k, 0.0) for k in FEATURES] for s in ss], dtype=float)
        y = np.array([s["y"] for s in ss], dtype=float)
        w = np.where(y > 0, 1.0, self.n_pos / max(1, len(y) - self.n_pos))  # seimbangkan kelas
        self.mu = np.average(X, axis=0, weights=w)
        Xc = X - self.mu
        W = np.diag(w)
        self.w = np.linalg.solve(Xc.T @ W @ Xc + 2.0 * np.eye(len(FEATURES)),
                                 Xc.T @ W @ (y - np.average(y, weights=w)))
        self.ok = True
        self.strength = min(1.0, self.n_pos / 30.0)

    def bonus(self, f):
        if not self.ok:
            return 0.0
        x = np.array([f.get(k, 0.0) for k in FEATURES]) - self.mu
        return float(np.clip(x @ self.w, -1.0, 1.0)) * self.strength


def examples_text(k=3, max_chars=1400):
    """Contoh gaya Claude untuk prompt AI lokal (yang skornya tinggi & bervariasi suasananya)."""
    ex = _load()["examples"]
    if not ex:
        return ""
    ex = sorted(ex, key=lambda e: (e.get("score", 0), e.get("t", 0)), reverse=True)
    pick, moods = [], set()
    for e in ex:
        if e.get("mood") in moods and len(ex) > k:
            continue
        pick.append(e)
        moods.add(e.get("mood"))
        if len(pick) >= k:
            break
    out = []
    for e in pick:
        out.append(json.dumps({"cuplikan": e.get("text", "")[:160], "hook_text": e.get("hook_text"),
                               "title": e.get("title"), "caption_tiktok": e.get("caption_tiktok"),
                               "caption_reels": e.get("caption_reels"), "hashtags": e.get("hashtags"),
                               "reason": e.get("reason")}, ensure_ascii=False))
    txt = "\n".join(out)
    return txt[:max_chars]


def summary():
    d = _load()
    n_pos = sum(1 for s in d["samples"] if s["y"] > 0)
    if not n_pos:
        return ""
    m = Model()
    if not m.ok:
        return (f"👨‍🏫 **Guru Claude:** {n_pos} klip pilihan Claude tersimpan — AI lokal mulai meniru setelah "
                f"{MIN_POS} klip.")
    return (f"👨‍🏫 **Guru Claude:** AI lokal sudah belajar dari {n_pos} klip pilihan Claude "
            f"(pengaruh {int(m.strength * 100)}%, {len(d['examples'])} contoh gaya tulisan).")
