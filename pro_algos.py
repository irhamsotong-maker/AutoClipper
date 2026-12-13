"""
Algoritma clipper profesional tambahan (gratis, offline, cepat).

Penilaian momen (dipakai algoritma bawaan; sebagian juga untuk merapikan hasil AI):
  1. Deteksi tawa            - "wkwk", "haha", "ngakak", [tertawa] + ledakan suara singkat
  2. Deteksi teriakan        - lonjakan volume mendadak dibanding sekitarnya
  3. Bicara makin cepat      - kecepatan kata naik dibanding rata-rata pembicara (tanda semangat/panik)
  4. Payoff di akhir         - puncak suara/tawa ada di 40% akhir klip (klimaks tidak terpotong)
  5. Hook 3 detik            - 3 detik pertama berisi kata kuat/pertanyaan/angka, bukan basa-basi
  6. Pertanyaan -> jawaban   - ada pertanyaan di awal dan jawabannya di dalam klip
  7. Angka & daftar          - "3 cara", "Rp 5 juta", "90 persen" (format listicle)
  8. Opini panas (hot take)  - "jujur", "menurut gue", "gak setuju", "unpopular opinion"
  9. Cerita (storytime)      - "jadi waktu itu", "gue pernah", "ceritanya"
 10. Penalti baca donasi/chat & obrolan teknis (mic, lag, setting, donasi)
 11. Koherensi topik         - klip yang pindah topik di tengah dihukum
 12. Durasi emas             - 22-40 detik (rata-rata tonton paling tinggi)
 13. Keragaman klip (MMR)    - klip yang isinya mirip satu sama lain tidak dipilih bersamaan
Penyuntingan:
 14. Hapus kata pengisi      - "eee", "emm", "anu", "hmm" dipotong seperti jump cut
 15. Audio pro               - EQ suara, kompresor, normalisasi -14 LUFS (standar TikTok/YouTube)
 16. Pertajam gambar         - unsharp halus setelah crop/scale (tidak blur di HP)
"""
import re
import math

LAUGH = re.compile(r"\b(?:w+k+w+k*[wk]*|(?:ha){2,}h?|(?:he){2,}h?|(?:hi){2,}h?|ngakak|wkwk\w*|lol|lmao|"
                   r"\[(?:tertawa|tawa|laugh\w*)\]|\((?:tertawa|tawa|laugh\w*)\))", re.I)
NUMBER_HOOK = re.compile(r"\b(?:\d+\s*(?:cara|tips|hal|alasan|langkah|kesalahan|rahasia|fakta|trik|jam|hari|"
                         r"tahun|kali|persen|%|juta|ribu|miliar|rb|jt|k)\b|rp\.?\s?\d|\$\s?\d|"
                         r"(?:satu|dua|tiga|empat|lima|sepuluh)\s+(?:cara|tips|hal|alasan|langkah|kesalahan))", re.I)
HOT_TAKE = re.compile(r"\b(?:jujur(?: aja)?|menurut (?:gue|gw|aku|saya)|gak setuju|nggak setuju|tidak setuju|"
                      r"unpopular opinion|hot take|kontroversial|sebenernya|sebenarnya|faktanya|ngaku|"
                      r"blak-blakan|terus terang|overrated|underrated|salah besar|bohong)\b", re.I)
STORY = re.compile(r"\b(?:jadi waktu itu|waktu itu|gue pernah|gw pernah|aku pernah|saya pernah|ceritanya|"
                   r"pas (?:gue|gw|aku|saya)|dulu (?:gue|gw|aku|saya)|tiba-tiba|terus tiba|true story|"
                   r"one time|i remember)\b", re.I)
BORING = re.compile(r"\b(?:makasih (?:donasi|kak|bang)|terima ?kasih (?:donasi|kak|bang|buat donasi)|donasi|"
                    r"saweria|trakteer|mic(?:nya)?|kedengeran|lag(?:i)? (?:nih|parah)?|ngelag|ping|fps|setting(?:an)?|"
                    r"resolusi|obs|bitrate|overlay|sponsor|giveaway|link di (?:bio|deskripsi)|kode promo)\b", re.I)
FILLER = re.compile(r"^(?:e{2,}h*|e+m+|h?m{2,}|hm+|u+m+|uh+|anu|eee+|emm+|ehm+|hmm+)[,.]?$", re.I)
WEAK_START = re.compile(r"^(?:oke|ok|nah|jadi|terus|eh|em|ya|yaudah|ya udah|so|and|um|uh)\b[,.]?\s", re.I)
QUESTION = re.compile(r"\?|\b(?:kenapa|gimana|bagaimana|apa(?:kah)?|siapa|kapan|berapa|why|how|what)\b", re.I)

ALGO_LIST = [
    "Kata hook & kalimat pembuka kuat", "Energi suara (momen ramai)", "Kepadatan bicara",
    "Penalti pembukaan/penutup stream", "Sinyal aksi game (suara, gerakan layar)", "Suara announcer game",
    "Pemilih AI (Claude / AI lokal)", "Belajar selera 👍/👎", "Guru Claude (lokal meniru Claude)",
    "Potong di batas kalimat & kata", "Hapus jeda hening", "Tracking wajah (YuNet)",
    "Deteksi facecam & layout streamer", "Subtitle kata per kata + penekanan", "Zoom/emoji/SFX otomatis",
    "Warna sesuai suasana (LUT)", "Cold open teaser", "Cover dari frame paling tajam", "Seri Part 1/2/3",
    "Safe zone TikTok/Reels/Shorts",
    "Deteksi tawa", "Deteksi teriakan", "Bicara makin cepat", "Payoff di akhir klip", "Hook 3 detik",
    "Pertanyaan → jawaban", "Angka & daftar (listicle)", "Opini panas (hot take)", "Cerita (storytime)",
    "Penalti baca donasi / obrolan teknis", "Koherensi topik", "Durasi emas 22-40 detik",
    "Keragaman klip (anti-kembar)", "Hapus kata pengisi (eee, emm)", "Audio pro -14 LUFS",
    "Pertajam gambar",
]


class Context:
    """Data per video yang dihitung sekali (baseline kecepatan bicara, kenyaringan)."""

    def __init__(self, segments, energy=None, hook_words=(), stopwords=()):
        self.segments = segments
        self.energy = energy
        self.hook_words = list(hook_words)
        self.stop = set(stopwords)
        rates = []
        for s in segments:
            d = s["end"] - s["start"]
            n = len(s.get("words") or s["text"].split())
            if d > 0.8 and n:
                rates.append(n / d)
        rates.sort()
        self.rate_med = rates[len(rates) // 2] if rates else 2.5
        self.toks = [set(_tokens(s["text"], self.stop)) for s in segments]


def _tokens(text, stop):
    return [w for w in re.findall(r"[a-zA-ZÀ-ɏ]{3,}", text.lower()) if w not in stop]


def _energy_slice(ctx, a, b):
    e = ctx.energy
    if e is None or not len(e):
        return None
    ia, ib = int(a), max(int(a) + 1, int(math.ceil(b)))
    if ia >= len(e):
        return None
    return e[ia:ib]


def signals(ctx, i, j):
    """Nilai tiap sinyal (kira-kira 0..1, penalti negatif) untuk klip kalimat i..j."""
    segs = ctx.segments[i:j + 1]
    start, end = segs[0]["start"], segs[-1]["end"]
    L = max(1e-3, end - start)
    text = " ".join(s["text"] for s in segs)
    out = {}
    # 1 tawa
    laughs = len(LAUGH.findall(text))
    out["tawa"] = min(1.0, laughs / 2.0)
    # 2 teriakan + 4 payoff (dari energi suara per detik)
    en = _energy_slice(ctx, start, end)
    if en is not None and len(en) >= 3:
        import numpy as np
        base = float(np.median(en))
        peak_i = int(np.argmax(en))
        jump = float(en[peak_i]) - base
        out["teriak"] = max(0.0, min(1.0, (jump - 1.0) / 2.0))
        pos = peak_i / max(1, len(en) - 1)
        out["payoff"] = 1.0 if 0.55 <= pos <= 0.95 else (0.4 if pos > 0.95 else 0.0)
    else:
        out["teriak"] = 0.0
        out["payoff"] = 0.0
    # tawa di akhir juga payoff
    tail = " ".join(s["text"] for s in segs if s["start"] >= start + 0.55 * L)
    if LAUGH.search(tail) or tail.rstrip().endswith("!"):
        out["payoff"] = max(out["payoff"], 0.8)
    # 3 bicara makin cepat
    rates = []
    for s in segs:
        d = s["end"] - s["start"]
        n = len(s.get("words") or s["text"].split())
        if d > 0.6:
            rates.append(n / d)
    if rates:
        r = max(rates)
        out["cepat"] = max(0.0, min(1.0, (r / max(0.5, ctx.rate_med) - 1.15) / 0.6))
    else:
        out["cepat"] = 0.0
    # 5 hook 3 detik
    w3 = []
    for s in segs:
        for w in (s.get("words") or []):
            if w["s"] < start + 3.0:
                w3.append(w["w"])
    first = (" ".join(w3) if w3 else segs[0]["text"][:40]).strip()
    HOOK_WORDS = ctx.hook_words
    lw = first.lower()
    hk = 0.0
    if QUESTION.search(first) or any(h in lw for h in HOOK_WORDS) or NUMBER_HOOK.search(first) \
            or LAUGH.search(first) or first.endswith("!"):
        hk = 1.0
    if WEAK_START.match(lw + " "):
        hk -= 0.6
    out["hook3"] = hk
    # 6 pertanyaan -> jawaban
    qa = 0.0
    for k, s in enumerate(segs[:max(1, len(segs) // 2)]):
        if "?" in s["text"] or (QUESTION.search(s["text"]) and k == 0):
            rest = sum(len(x["text"].split()) for x in segs[k + 1:])
            if rest >= 15:
                qa = 1.0
                break
    out["tanya_jawab"] = qa
    # 7, 8, 9
    out["angka"] = min(1.0, len(NUMBER_HOOK.findall(text)) / 1.5)
    out["opini"] = min(1.0, len(HOT_TAKE.findall(text)) / 2.0)
    out["cerita"] = 1.0 if STORY.search(" ".join(s["text"] for s in segs[:3])) else 0.0
    # 10 penalti donasi / teknis
    out["membosankan"] = -min(1.0, len(BORING.findall(text)) / 2.0)
    # 11 koherensi topik: kemiripan kata paruh pertama vs kedua
    if j - i >= 3:
        mid = (i + j) // 2
        A = set().union(*ctx.toks[i:mid + 1])
        B = set().union(*ctx.toks[mid + 1:j + 1])
        if len(A) >= 6 and len(B) >= 6:
            jac = len(A & B) / max(1, len(A | B))
            out["koheren"] = -0.6 if jac < 0.03 else (0.3 if jac > 0.12 else 0.0)
        else:
            out["koheren"] = 0.0
    else:
        out["koheren"] = 0.0
    # 12 durasi emas
    out["durasi_emas"] = 1.0 if 22 <= L <= 40 else (0.4 if 16 <= L <= 55 else 0.0)
    return out


WEIGHTS = {"tawa": 1.3, "teriak": 1.0, "cepat": 0.6, "payoff": 0.9, "hook3": 1.1, "tanya_jawab": 0.7,
           "angka": 0.6, "opini": 0.7, "cerita": 0.6, "membosankan": 1.6, "koheren": 1.0, "durasi_emas": 0.5}


def score(ctx, i, j):
    sg = signals(ctx, i, j)
    return sum(WEIGHTS[k] * v for k, v in sg.items())


def top_signals(ctx, i, j, k=3):
    names = {"tawa": "ada tawa", "teriak": "teriakan/kaget", "cepat": "bicara makin cepat", "payoff": "klimaks di akhir",
             "hook3": "pembuka kuat", "tanya_jawab": "pertanyaan + jawaban", "angka": "angka/daftar",
             "opini": "opini panas", "cerita": "cerita", "durasi_emas": "durasi pas"}
    sg = signals(ctx, i, j)
    good = sorted(((WEIGHTS[n] * v, n) for n, v in sg.items() if v > 0.3 and n in names), reverse=True)
    return [names[n] for _, n in good[:k]]


def similarity(ctx, a, b):
    """Kemiripan isi dua klip (i,j) - Jaccard kata penting."""
    A = set().union(*ctx.toks[a[0]:a[1] + 1]) if a[1] >= a[0] else set()
    B = set().union(*ctx.toks[b[0]:b[1] + 1]) if b[1] >= b[0] else set()
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def is_filler(word):
    return bool(FILLER.match(word.strip().lower()))


def filler_cuts(words, s, e, pad=0.03):
    """Interval absolut kata pengisi yang dipotong (hanya kata pengisi yang berdiri sendiri, > 0,18 dtk)."""
    cuts = []
    for k, w in enumerate(words):
        if w["e"] <= s or w["s"] >= e or not is_filler(w["w"]):
            continue
        if w["e"] - w["s"] < 0.18:
            continue
        a, b = w["s"] + pad, w["e"] - pad
        # jangan potong kata pertama/terakhir klip (sudah dirapikan di tempat lain)
        if k == 0 or k == len(words) - 1:
            continue
        cuts.append((a, b))
    return cuts


AUDIO_PRO = ("highpass=f=70,lowpass=f=16000,"
             "equalizer=f=3000:t=q:w=1.2:g=2,"
             "acompressor=threshold=-20dB:ratio=3:attack=8:release=180:makeup=2")
SHARPEN = "unsharp=5:5:0.45:5:5:0"


def normalize_lufs(ffmpeg, path, run_ffmpeg, target=-14.0, no_window=0):
    """Samakan kenyaringan klip jadi ke -14 LUFS / puncak -1.5 dBTP (standar TikTok/Reels/YouTube)
    dengan loudnorm 2 tahap (ukur dulu, lalu koreksi). Video tidak di-encode ulang. Kembalikan LUFS awal."""
    import json
    import subprocess
    import os
    from pathlib import Path
    spec = f"I={target}:TP=-1.5:LRA=11"
    p = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
                        f"loudnorm={spec}:print_format=json", "-f", "null", "-"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=no_window)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p.stderr, flags=re.S)
    if not m:
        return None
    d = json.loads(m.group(0))
    cur = float(d["input_i"])
    if cur < -60 or abs(cur - target) < 0.5 and float(d["input_tp"]) <= -1.0:
        return cur
    af = (f"loudnorm={spec}:measured_I={d['input_i']}:measured_TP={d['input_tp']}:measured_LRA={d['input_lra']}"
          f":measured_thresh={d['input_thresh']}:offset={d['target_offset']}:linear=false,aresample=48000")
    tmp = Path(path).with_name(Path(path).stem + "_ln.mp4")
    run_ffmpeg(["-i", str(path), "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af", af,
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp)])
    os.replace(tmp, path)
    return cur
