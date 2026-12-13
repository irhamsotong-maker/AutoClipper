"""
Otak AI berbayar: Claude API (Anthropic) untuk memilih momen viral, judul hook, caption per platform,
hashtag, alasan, dan momen cold-open.

- Hanya TEKS transkrip (+ beberapa gambar kecil kalau "Claude melihat gambar" aktif) yang dikirim.
  Video tetap di komputer Anda.
- API key disimpan lokal di efek/settings.json (tidak pernah ikut ke GitHub) atau di
  variabel lingkungan ANTHROPIC_API_KEY.
- Dipanggil langsung lewat HTTP (requests) - tidak perlu paket tambahan.
Dokumentasi: https://platform.claude.com/docs/en/api/overview
"""
import os
import re
import json
import time
import base64
import subprocess
from pathlib import Path

import requests

API_BASE = "https://api.anthropic.com/v1"
API_VERSION = "2026-10-21"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

MODELS = {
    "Sonnet 5.5 (disarankan)": "claude-sonnet-5-5",
    "Haiku 5.5 (paling hemat)": "claude-haiku-5-5",
    "Opus 5.5 (kualitas tertinggi)": "claude-opus-5-5",
}
# USD per juta token (input, output) - platform.claude.com/docs/en/about-claude/pricing
PRICES = {
    "claude-sonnet-5-5": [(0, 2.00, 10.00)],
    "claude-opus-5-5": [(0, 4.00, 20.00)],
    "claude-haiku-5-5": [(0, 0.10, 0.50), (100_000, 0.50, 2.50)],  # harga naik untuk prompt > 100k token
}
MAX_PROMPT_TOKENS = 150_000  # transkrip lebih panjang dipecah per bagian
IMG_W, IMG_H = 480, 270
MOODS = ["horor", "lucu", "aksi", "emosional", "informatif", "natural"]


class ClaudeError(Exception):
    pass


# ------------------------------------------------------------------ kunci & biaya
def get_key(settings_key=None):
    return (settings_key or "").strip() or os.environ.get("ANTHROPIC_API_KEY", "").strip()


def mask(key):
    return (key[:10] + "…" + key[-4:]) if key and len(key) > 16 else ("(kosong)" if not key else "…")


def cost(model, in_tok, out_tok):
    tiers = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    pin, pout = tiers[0][1], tiers[0][2]
    for threshold, a, b in tiers:
        if in_tok > threshold:
            pin, pout = a, b
    return in_tok / 1e6 * pin + out_tok / 1e6 * pout


def est_tokens(text):
    # perkiraan kasar: bahasa Indonesia ~3,3 karakter per token
    return int(len(text) / 3.3) + 50


def image_tokens(n):
    return int(n * IMG_W * IMG_H / 750)


# ------------------------------------------------------------------ HTTP
FRIENDLY = {
    "authentication_error": "API key tidak valid / sudah dicabut. Cek lagi di platform.claude.com → API keys.",
    "billing_error": "Masalah tagihan / saldo kredit habis. Isi saldo di platform.claude.com/settings/billing.",
    "permission_error": "API key tidak punya izin untuk model ini (cek workspace / izin key).",
    "not_found_error": "Model tidak ditemukan untuk akun ini.",
    "rate_limit_error": "Batas pemakaian/kecepatan tercapai. Tunggu sebentar atau cek batas belanja di Console.",
    "request_too_large": "Permintaan terlalu besar (transkrip/gambar terlalu banyak).",
    "overloaded_error": "Server Claude sedang sangat sibuk. Coba lagi beberapa saat lagi.",
    "api_error": "Gangguan di server Claude. Coba lagi beberapa saat lagi.",
    "timeout_error": "Permintaan ke Claude kehabisan waktu.",
}


def _headers(key, workspace=None):
    h = {"Authorization": f"Bearer {key}", "anthropic-version": API_VERSION, "content-type": "application/json"}
    if workspace:
        h["anthropic-workspace-id"] = workspace.strip()
    return h


def _raise_for(r):
    try:
        body = r.json()
        err = body.get("error", {})
        etype = err.get("type", "")
        msg = err.get("message", "")
        code = (err.get("details") or {}).get("error_code", "")
        rid = body.get("request_id") or r.headers.get("request-id", "")
    except Exception:
        etype, msg, code, rid = "", r.text[:200], "", r.headers.get("request-id", "")
    friendly = FRIENDLY.get(etype, "")
    if code == "enforced_spend_limit_reached":
        friendly = "Batas belanja bulanan akun API tercapai. Naikkan batas / isi saldo di Console."
    raise ClaudeError(f"Claude API {r.status_code} {etype}: {friendly or msg} (request-id {rid})".strip())


def _post(path, payload, key, workspace=None, timeout=600, attempts=3):
    last = None
    for i in range(attempts):
        try:
            r = requests.post(f"{API_BASE}/{path}", headers=_headers(key, workspace), json=payload, timeout=timeout)
        except requests.RequestException as e:
            last = ClaudeError(f"Tidak bisa menghubungi Claude API: {e}")
            time.sleep(min(8, 1.5 * 2 ** i))
            continue
        if r.status_code == 200:
            return r.json()
        should = r.headers.get("x-should-retry")
        retryable = r.status_code in (429, 500, 502, 503, 504, 529) and should != "false"
        if r.status_code == 429:
            try:
                if (r.json().get("error", {}).get("details") or {}).get("error_code") == "enforced_spend_limit_reached":
                    retryable = False
            except Exception:
                pass
        if not retryable or i == attempts - 1:
            _raise_for(r)
        wait = r.headers.get("retry-after")
        time.sleep(min(30, float(wait)) if wait and wait.replace(".", "").isdigit() else min(8, 1.5 * 2 ** i))
    raise last or ClaudeError("Claude API gagal")


def test_key(key, workspace=None):
    """Cek API key tanpa memakai token (daftar model). Kembalikan (ok, pesan)."""
    if not key:
        return False, "API key masih kosong."
    try:
        r = requests.get(f"{API_BASE}/models", headers=_headers(key, workspace), params={"limit": 20}, timeout=30)
    except requests.RequestException as e:
        return False, f"Tidak bisa menghubungi Claude API: {e}"
    if r.status_code != 200:
        try:
            _raise_for(r)
        except ClaudeError as e:
            return False, str(e)
    ids = [m.get("id", "") for m in r.json().get("data", [])]
    ok_models = [name for name, mid in MODELS.items() if mid in ids]
    note = f" Model tersedia: {', '.join(ok_models)}." if ok_models else ""
    return True, f"API key valid ✅{note}"


# ------------------------------------------------------------------ bahan untuk Claude
def _ts(t):
    t = max(0, int(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def transcript_lines(segments, action=None):
    lines = []
    for i, s in enumerate(segments):
        mark = ""
        if action is not None and len(action):
            a, b = int(s["start"] / 0.5), max(int(s["start"] / 0.5) + 1, int(s["end"] / 0.5))
            if a < len(action) and float(max(action[a:b])) > 1.2:
                mark = " 🔥"
        lines.append(f"[{i}] {_ts(s['start'])}-{_ts(s['end'])}{mark} {s['text']}")
    return lines


def grab_frames(ffmpeg, video, times):
    """JPEG kecil (480x270) di waktu-waktu tertentu -> list (detik, base64)."""
    out = []
    for t in times:
        p = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0, t):.2f}", "-i", str(video),
                            "-frames:v", "1", "-vf", f"scale={IMG_W}:{IMG_H}:force_original_aspect_ratio=decrease,"
                            f"pad={IMG_W}:{IMG_H}:(ow-iw)/2:(oh-ih)/2", "-q:v", "6", "-f", "image2", "-c:v", "mjpeg",
                            "pipe:1"], capture_output=True, creationflags=NO_WINDOW)
        if p.returncode == 0 and p.stdout:
            out.append((t, base64.b64encode(p.stdout).decode()))
    return out


def frame_times(duration, action=None, overview=20, peaks=10):
    times = [duration * (i + 0.5) / overview for i in range(overview)]
    if action is not None and len(action):
        import numpy as np
        a = np.array(action, dtype=float)
        order = np.argsort(-a)
        chosen = []
        for idx in order:
            t = idx * 0.5
            if all(abs(t - c) > 20 for c in chosen):
                chosen.append(t)
            if len(chosen) >= peaks:
                break
        times += chosen
    return sorted(set(round(t, 1) for t in times if 0 <= t < duration))


SYSTEM = """Kamu adalah editor video pendek profesional yang sudah membuat ratusan klip viral TikTok, Instagram Reels, dan YouTube Shorts untuk streamer dan podcaster Indonesia. Kamu paham bahasa gaul, sarkasme, lelucon, dan budaya internet Indonesia.

Tugasmu: dari transkrip bernomor sebuah video panjang, pilih momen yang PALING berpotensi viral sebagai klip vertikal berdiri sendiri.

Kriteria klip viral (urut dari yang terpenting):
1. HOOK 1-3 detik pertama: klip harus mulai di kalimat/kejadian yang langsung bikin penasaran. Buang basa-basi di awal ("oke jadi", "nah", "eee") dengan mengatur start_s.
2. EMOSI kuat: takut, kaget, ngakak, marah, haru, kagum, atau reaksi spontan.
3. PAYOFF: ada punchline / hasil / jawaban sebelum klip berakhir. Jangan berhenti sebelum klimaksnya.
4. MANDIRI: bisa dipahami penonton baru tanpa menonton video lengkap.
5. TEMPO: padat, sedikit jeda kosong. Akhiri tepat setelah payoff (lebih baik bisa di-loop).
Hindari: pembukaan stream (salam, absen, cek mic, nunggu loading), penutup (subscribe, sampai jumpa), baca donasi/sponsor, bagian teknis membosankan.
Baris bertanda 🔥 = gameplay/suara sedang ramai (aksi). Untuk streaming game, momen terbaik biasanya gabungan aksi 🔥 + reaksi spontan streamer.

Untuk tiap klip tulis dalam bahasa yang sama dengan transkrip:
- hook_text: teks hook di layar, maks 8 kata, bikin penasaran tapi jujur (bukan clickbait menipu).
- title: judul postingan maks 70 karakter.
- caption_tiktok, caption_reels: 1-2 kalimat natural + ajakan komentar. title_shorts: maks 90 karakter.
- hashtags: 5-8 hashtag relevan (campur umum & spesifik).
- reason: 1-2 kalimat kenapa momen ini akan perform.
- cold_open_s: detik (absolut, dari video asli) momen paling puncak di dalam klip untuk teaser 2 detik di awal, atau null.
Gunakan HANYA alat pilih_klip untuk menjawab."""

TOOL = {
    "name": "pilih_klip",
    "description": "Kembalikan daftar klip viral yang dipilih dari transkrip, urut dari yang terbaik.",
    "input_schema": {
        "type": "object",
        "properties": {
            "clips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "from": {"type": "integer", "description": "nomor kalimat awal"},
                        "to": {"type": "integer", "description": "nomor kalimat akhir (inklusif)"},
                        "start_s": {"type": "number", "description": "detik mulai presisi (boleh di dalam kalimat awal untuk buang basa-basi)"},
                        "end_s": {"type": "number", "description": "detik selesai presisi"},
                        "hook_text": {"type": "string"},
                        "title": {"type": "string"},
                        "caption_tiktok": {"type": "string"},
                        "caption_reels": {"type": "string"},
                        "title_shorts": {"type": "string"},
                        "hashtags": {"type": "array", "items": {"type": "string"}},
                        "mood": {"type": "string", "enum": MOODS},
                        "reason": {"type": "string"},
                        "scores": {
                            "type": "object",
                            "properties": {k: {"type": "integer", "minimum": 1, "maximum": 10}
                                           for k in ("hook", "emosi", "payoff", "mandiri")},
                        },
                        "viral_score": {"type": "integer", "minimum": 1, "maximum": 100},
                        "cold_open_s": {"type": ["number", "null"]},
                    },
                    "required": ["from", "to", "hook_text", "title", "caption_tiktok", "hashtags", "mood",
                                 "reason", "viral_score"],
                },
            }
        },
        "required": ["clips"],
    },
}


def _snap(segments, i, j, start_s, end_s):
    """Rapikan start/end ke batas kata."""
    s = segments[i]["start"]
    e = segments[j]["end"]
    words = [w for seg in segments[i:j + 1] for w in (seg.get("words") or [])]
    if start_s is not None and s - 1.0 <= start_s <= segments[i]["end"]:
        cand = [w["s"] for w in words if w["s"] >= start_s - 0.15]
        s = cand[0] if cand else s
    if end_s is not None and segments[j]["start"] <= end_s <= e + 1.0:
        cand = [w["e"] for w in words if w["e"] <= end_s + 0.15]
        e = cand[-1] if cand else e
    return s, e


def select_clips(segments, n, min_len, max_len, key, model="claude-sonnet-5-5", workspace=None, content="",
                 game="", action=None, duration=0.0, taste="", frames=None, progress=None, fits=None,
                 extra_note=""):
    """Panggil Claude. Kembalikan (clips, info) dengan info = {in_tok, out_tok, cost, calls, raw}."""
    lines = transcript_lines(segments, action)
    chunks, cur, tok = [], [], 0
    for ln in lines:
        t = est_tokens(ln)
        if tok + t > MAX_PROMPT_TOKENS and cur:
            chunks.append(cur)
            cur, tok = [], 0
        cur.append(ln)
        tok += t
    if cur:
        chunks.append(cur)
    per = max(1, -(-n // len(chunks)) + (1 if len(chunks) > 1 else 0))
    info = {"in_tok": 0, "out_tok": 0, "cost": 0.0, "calls": 0, "raw": []}
    found = []
    for ci, ch in enumerate(chunks):
        if progress:
            progress(ci / len(chunks), f"Claude menganalisis transkrip ({ci + 1}/{len(chunks)})...")
        intro = (f"Jenis video: {content or 'umum'}{' — game ' + game if game else ''}. Durasi video: {_ts(duration)}.\n"
                 f"Pilih {per} klip terbaik, durasi tiap klip {int(min_len)}-{int(max_len)} detik, tidak saling tumpang "
                 f"tindih, urut dari yang paling berpotensi viral.\n")
        if taste:
            intro += f"Selera pemilik channel (dari penilaian 👍/👎 sebelumnya): {taste}\n"
        if extra_note:
            intro += extra_note.strip() + "\n"
        content_blocks = []
        if frames and ci == 0:
            content_blocks.append({"type": "text", "text": "Cuplikan gambar dari video (untuk konteks visual):"})
            for t, b64 in frames:
                content_blocks.append({"type": "text", "text": f"Frame {_ts(t)}"})
                content_blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                                   "data": b64}})
        content_blocks.append({"type": "text", "text": intro + "\nTRANSKRIP:\n" + "\n".join(ch)})
        payload = {
            "model": model,
            "max_tokens": min(16000, 1200 + 700 * per),
            "system": SYSTEM,
            "messages": [{"role": "user", "content": content_blocks}],
            "tools": [TOOL],
            "tool_choice": {"type": "tool", "name": "pilih_klip"},
        }
        resp = _post("messages", payload, key, workspace)
        info["calls"] += 1
        u = resp.get("usage", {})
        it = int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0) or 0)
        ot = int(u.get("output_tokens", 0))
        info["in_tok"] += it
        info["out_tok"] += ot
        info["cost"] += cost(model, it, ot)
        if resp.get("stop_reason") == "refusal":
            raise ClaudeError("Claude menolak memproses bagian ini.")
        tool_in = next((b.get("input") for b in resp.get("content", []) if b.get("type") == "tool_use"), None)
        if not tool_in:
            raise ClaudeError("Claude tidak mengembalikan daftar klip.")
        info["raw"].append(tool_in)
        info.setdefault("dataset", []).append({"transkrip": "\n".join(ch), "jawaban": tool_in, "model": model})
        for c in tool_in.get("clips", []):
            cl = clip_from_ai(c, segments, min_len, max_len, "claude")
            if cl:
                found.append(cl)
    found.sort(key=lambda c: c["score"], reverse=True)
    clips = []
    for c in found:
        if fits is None or fits(c["start"], c["end"], clips):
            clips.append(c)
        if len(clips) >= n:
            break
    return clips, info


def clip_from_ai(c, segments, min_len, max_len, by):
    """Ubah satu jawaban AI (Claude / Ollama) menjadi klip yang aman dipakai. None kalau tidak valid."""
    try:
        i, j = int(c["from"]), int(c["to"])
    except Exception:
        return None
    i, j = max(0, min(i, j)), min(len(segments) - 1, max(i, j))
    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    s, e = _snap(segments, i, j, num(c.get("start_s")), num(c.get("end_s")))
    while e - s < min_len and j < len(segments) - 1:
        j += 1
        e = segments[j]["end"]
    while e - s > max_len and j > i:
        j -= 1
        e = segments[j]["end"]
    if e - s < min_len * 0.6:
        return None
    tags = c.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.replace(",", " ").split()
    tags = ["#" + str(t).lstrip("#").replace(" ", "") for t in tags if str(t).strip().lstrip("#")][:8]
    cold = num(c.get("cold_open_s"))
    if cold is not None and not (s + 0.8 <= cold <= e - 0.6):
        cold = None
    mood = str(c.get("mood") or "").lower().strip()
    try:
        score = int(float(c.get("viral_score", c.get("score", 70))))
    except Exception:
        score = 70
    hook = str(c.get("hook_text") or c.get("title") or "").strip()
    title = str(c.get("title") or hook).strip()
    if not hook:
        return None
    return {
        "start": s, "end": e, "title": hook[:90], "post_title": title[:90],
        "caption": str(c.get("caption_tiktok") or c.get("caption") or "").strip()[:500],
        "caption_reels": str(c.get("caption_reels") or "").strip()[:500],
        "title_shorts": str(c.get("title_shorts") or title).strip()[:100],
        "hashtags": tags, "mood": mood if mood in MOODS else None,
        "reason": str(c.get("reason") or "").strip()[:300],
        "scores": c.get("scores") if isinstance(c.get("scores"), dict) else {},
        "score": max(1, min(100, score)), "cold_open": cold, "by": by,
    }


def estimate(segments, model, action=None, n_frames=0, n_clips=5):
    txt = "\n".join(transcript_lines(segments, action))
    it = est_tokens(txt) + est_tokens(SYSTEM) + 600 + image_tokens(n_frames) + 40 * n_frames
    ot = 300 + 330 * n_clips
    return it, ot, cost(model, it, ot)
