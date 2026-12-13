"""
Otak AI lokal (Ollama) - versi PRO. Gratis & offline.

Mengerjakan hal yang sama dengan mode Claude, dengan model di komputer Anda:
- memilih momen viral dengan rumus yang sama (hook, emosi, payoff, mandiri)
- teks hook di layar, judul postingan, caption TikTok / Reels / judul Shorts, hashtag
- alasan, skor, suasana (untuk warna otomatis) & detik puncak (untuk cold open)
- opsional: "melihat gambar" dengan model vision lokal (qwen2.5vl, gemma3, llava, minicpm-v, ...)
  cuplikan layar diubah jadi deskripsi singkat lalu diselipkan ke transkrip.
"""
import re
import json
import math

import requests

import claude_ai

OLLAMA = "http://127.0.0.1:11434"
CTX = 8192
CHUNK_CHARS = 8000
VISION_HINTS = ("qwen2.5vl", "qwen2.5-vl", "qwen3-vl", "qwen3vl", "gemma3", "llava", "minicpm-v", "llama3.2-vision",
                "moondream", "granite3.2-vision", "mistral-small3", "bakllava", "llama4")
VISION_SUGGEST = "qwen2.5vl:7b"

# skema JSON (Ollama >= 0.5 bisa memaksa format ini, model kecil jadi jauh lebih rapi)
SCHEMA = {
    "type": "object",
    "properties": {"clips": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "from": {"type": "integer"}, "to": {"type": "integer"},
            "start_s": {"type": "number"},
            "hook_text": {"type": "string"}, "title": {"type": "string"},
            "caption_tiktok": {"type": "string"}, "caption_reels": {"type": "string"},
            "title_shorts": {"type": "string"},
            "hashtags": {"type": "array", "items": {"type": "string"}},
            "mood": {"type": "string", "enum": claude_ai.MOODS},
            "reason": {"type": "string"},
            "viral_score": {"type": "integer"},
            "cold_open_s": {"type": "number"},
        },
        "required": ["from", "to", "hook_text", "title", "caption_tiktok", "caption_reels", "title_shorts",
                     "hashtags", "mood", "reason", "viral_score", "cold_open_s"],
    }}},
    "required": ["clips"],
}


# ------------------------------------------------------------------ Ollama
def models():
    try:
        r = requests.get(f"{OLLAMA}/api/tags", timeout=2)
        return [m["name"] for m in r.json().get("models", []) if "embed" not in m["name"]]
    except Exception:
        return []


def is_vision(name):
    try:
        r = requests.post(f"{OLLAMA}/api/show", json={"model": name}, timeout=5)
        caps = r.json().get("capabilities")
        if isinstance(caps, list):
            return "vision" in caps
    except Exception:
        pass
    n = name.lower()
    return any(h in n for h in VISION_HINTS) and not n.startswith("gemma3:1b")


def vision_model(text_model=None):
    """Model lokal yang bisa melihat gambar (utamakan model teks yang sama kalau ia bisa)."""
    ms = models()
    if text_model and text_model in ms and is_vision(text_model):
        return text_model
    order = ["qwen2.5vl", "qwen3-vl", "gemma3", "minicpm-v", "llama3.2-vision", "llava"]
    cand = sorted((m for m in ms if is_vision(m)),
                  key=lambda m: next((i for i, o in enumerate(order) if m.lower().startswith(o)), 99))
    return cand[0] if cand else None


def _generate(model, prompt, images=None, fmt=None, num_predict=None, keep_alive="5m"):
    body = {"model": model, "prompt": prompt, "stream": False, "think": False, "keep_alive": keep_alive,
            "options": {"temperature": 0.35, "num_ctx": CTX}}
    if num_predict:
        body["options"]["num_predict"] = num_predict
    if images:
        body["images"] = images
    if fmt is not None:
        body["format"] = fmt
    r = requests.post(f"{OLLAMA}/api/generate", json=body, timeout=900)
    if r.status_code != 200 and isinstance(fmt, dict):
        body["format"] = "json"  # Ollama lama belum kenal skema
        r = requests.post(f"{OLLAMA}/api/generate", json=body, timeout=900)
    if r.status_code == 400 and "think" in r.text:
        body.pop("think", None)
        r = requests.post(f"{OLLAMA}/api/generate", json=body, timeout=900)
    if r.status_code != 200:
        raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
    txt = r.json().get("response", "")
    return re.sub(r"<think>.*?</think>", "", txt, flags=re.S).strip()


def _json(txt):
    m = re.search(r"\{.*\}", txt, flags=re.S)
    return json.loads(m.group(0) if m else txt)


def unload(model):
    try:
        requests.post(f"{OLLAMA}/api/generate", json={"model": model, "keep_alive": 0}, timeout=10)
    except Exception:
        pass


# ------------------------------------------------------------------ melihat gambar
def describe_frames(model, frames, progress=None, batch=4):
    """frames: list (detik, base64 jpg) -> list (detik, deskripsi singkat)."""
    out = []
    groups = [frames[i:i + batch] for i in range(0, len(frames), batch)]
    for gi, grp in enumerate(groups):
        if progress:
            progress(gi / max(1, len(groups)), f"AI lokal melihat cuplikan layar ({gi + 1}/{len(groups)})...")
        prompt = (f"Ada {len(grp)} gambar cuplikan dari sebuah video, berurutan. Untuk SETIAP gambar tulis 1 kalimat "
                  "pendek (maks 15 kata, bahasa Indonesia): apa yang terjadi di layar, ekspresi wajah orang (kalau "
                  "ada), dan suasananya (gelap/seram/ramai/lucu/tegang). Jawab HANYA JSON: "
                  '{"desc":["...","..."]}')
        try:
            data = _json(_generate(model, prompt, images=[b for _, b in grp], fmt="json", num_predict=60 * len(grp)))
            descs = data.get("desc") or data.get("descriptions") or []
        except Exception as ex:
            print("Deskripsi gambar gagal:", ex)
            descs = []
        for (t, _), d in zip(grp, descs):
            d = re.sub(r"\s+", " ", str(d)).strip()[:120]
            if d:
                out.append((t, d))
    return out


# ------------------------------------------------------------------ pilih klip
RULES = """Kamu editor video pendek profesional yang sudah membuat ratusan klip viral TikTok, Reels, dan Shorts untuk streamer & podcaster Indonesia. Kamu paham bahasa gaul dan lelucon Indonesia.

Pilih momen yang PALING berpotensi viral sebagai klip vertikal yang berdiri sendiri. Kriteria (urut terpenting):
1. HOOK 1-3 detik pertama: klip mulai di kalimat/kejadian yang langsung bikin penasaran. Kalau kalimat pertama diawali basa-basi ("oke jadi", "nah", "eee"), isi start_s = detik kata penting pertama.
2. EMOSI kuat: takut, kaget, ngakak, marah, haru, kagum, reaksi spontan.
3. PAYOFF: ada punchline / hasil sebelum klip selesai. Jangan berhenti sebelum klimaks.
4. MANDIRI: dipahami penonton baru tanpa konteks.
5. Akhiri tepat setelah payoff.
JANGAN pilih: pembukaan (salam, absen, cek mic, nunggu loading), penutup (subscribe, sampai jumpa), baca donasi/sponsor.
"""


def highlights(segments, n_clips, min_len, max_len, model, progress=None, action=None, duration=0.0, errors=None,
               taste="", visual=None, game_note="", examples=""):
    """Kembalikan list klip (format sama dengan mode Claude, by='lokal'). Belum diurutkan selera."""
    def mark(sg):
        if action is None or not len(action):
            return ""
        a, b = int(sg["start"] / 0.5), max(int(sg["start"] / 0.5) + 1, int(sg["end"] / 0.5))
        v = float(action[a:b].max()) if a < len(action) else 0.0
        return " 🔥" if v > 1.2 else ""
    items = [(s["start"], f"[{i}] ({s['start']:.1f}-{s['end']:.1f}s){mark(s)} {s['text']}")
             for i, s in enumerate(segments)]
    for t, d in visual or []:
        items.append((t + 0.01, f"    (layar {t:.0f}s: {d})"))
    items.sort(key=lambda x: x[0])
    lines = [x[1] for x in items]
    chunks, cur, size = [], [], 0
    for ln in lines:
        if size + len(ln) > CHUNK_CHARS - len(examples) * 0.6 and cur:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append(cur)
    per = max(1, math.ceil(n_clips / len(chunks)) + (1 if len(chunks) > 1 else 0))
    found = []
    for ci, ch in enumerate(chunks):
        if progress:
            progress(ci / len(chunks), f"AI lokal ({model}) membaca bagian {ci + 1}/{len(chunks)}...")
        prompt = (RULES
                  + ("Baris bertanda 🔥 = gameplay/suara sedang ramai. Momen terbaik biasanya aksi 🔥 + reaksi "
                     "spontan streamer.\n" if action is not None else "")
                  + (f"{game_note}\n" if game_note else "")
                  + ("Baris '(layar ...)' = deskripsi gambar di detik itu, pakai untuk memahami kejadian visual.\n"
                     if visual else "")
                  + (f"Selera pemilik channel: {taste}\n" if taste else "")
                  + (f"\nContoh klip yang pernah dipilih editor senior (tiru GAYA tulisan & cara memilihnya, "
                     f"jangan salin isinya):\n{examples}\n" if examples else "")
                  + f"\nPilih maksimal {per} klip, tiap klip = kalimat berurutan nomor 'from' sampai 'to', durasi "
                    f"{int(min_len)}-{int(max_len)} detik, tidak tumpang tindih.\n"
                    "Untuk tiap klip (bahasa sama dengan transkrip):\n"
                    "- hook_text: teks di layar maks 8 kata, bikin penasaran tapi jujur\n"
                    "- title: judul postingan maks 70 karakter\n"
                    "- caption_tiktok & caption_reels: 1-2 kalimat natural + ajakan komentar (beda gaya)\n"
                    "- title_shorts: judul YouTube Shorts maks 90 karakter\n"
                    "- hashtags: 5-7 hashtag relevan\n"
                    f"- mood: salah satu {', '.join(claude_ai.MOODS)}\n"
                    "- reason: 1 kalimat kenapa momen ini akan viral\n"
                    "- viral_score: 1-100\n"
                    "- cold_open_s: detik (angka dari transkrip) momen PALING puncak di dalam klip\n"
                    "Jawab HANYA JSON: {\"clips\":[{...}]}\n\nTRANSKRIP:\n" + "\n".join(ch))
        try:
            data = _json(_generate(model, prompt, fmt=SCHEMA, num_predict=450 * per + 200))
        except Exception as e:
            print("Ollama gagal di bagian", ci + 1, e)
            if errors is not None:
                errors.append(str(e)[:200])
            continue
        for c in data.get("clips", []) if isinstance(data, dict) else []:
            if not isinstance(c, dict):
                continue
            cl = claude_ai.clip_from_ai(c, segments, min_len, max_len, "lokal")
            if cl:
                found.append(cl)
    return found
