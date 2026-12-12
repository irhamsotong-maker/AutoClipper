"""
Mode Game untuk AutoClipper: mencari momen seru di video gameplay
(Mobile Legends, PUBG, GTA, Free Fire, Valorant, dll.) tanpa bergantung pada omongan.

Sinyal yang dipakai (per 0,5 detik):
  - Suara aksi: kenyaringan + lonjakan suara mendadak (tembakan, ledakan, skill, teamfight)
  - Gerakan layar: seberapa banyak gambar berubah (pertarungan, kejar-kejaran, kamera kill)
  - Suara announcer / streamer: "Savage", "Maniac", "Winner winner chicken dinner", teriakan, dll.
"""
import re
import json
import subprocess
from pathlib import Path

import numpy as np

BIN = 0.5  # detik per titik analisis

# kata kunci announcer & reaksi streamer -> (bobot, judul)
KEYWORDS = [
    # Mobile Legends
    (r"\bsavage\b", 6.0, "SAVAGE!"), (r"\bmaniac\b", 5.0, "MANIAC!"), (r"\btriple kill\b", 4.0, "TRIPLE KILL!"),
    (r"\bdouble kill\b", 2.5, "DOUBLE KILL!"), (r"\blegendary\b", 4.0, "LEGENDARY!"),
    (r"\bgodlike\b", 3.5, "GODLIKE!"), (r"\bunstoppable\b", 3.0, "UNSTOPPABLE!"),
    (r"\bwiped out\b", 4.0, "WIPED OUT!"), (r"\bshut ?down\b", 2.5, "SHUTDOWN!"),
    (r"\bfirst blood\b", 2.0, "FIRST BLOOD!"), (r"\bmega kill\b", 3.0, "MEGA KILL!"),
    (r"\blord\b", 1.5, "REBUT LORD!"), (r"\bvictory\b", 3.0, "VICTORY!"),
    # PUBG / Free Fire / battle royale
    (r"winner winner|chicken dinner", 6.0, "WINNER WINNER CHICKEN DINNER!"), (r"\bbooyah\b", 6.0, "BOOYAH!"),
    (r"\bknock(ed)?\b", 1.5, "KNOCK!"), (r"\bheadshot\b", 2.5, "HEADSHOT!"), (r"\bclutch\b", 3.0, "CLUTCH!"),
    (r"\bace\b", 3.0, "ACE!"), (r"\bsquad wipe\b", 4.0, "SQUAD WIPE!"),
    # GTA / umum
    (r"\bwasted\b", 3.0, "WASTED!"), (r"\bmission passed\b", 3.0, "MISSION PASSED!"),
    # reaksi streamer (Indonesia & Inggris)
    (r"\banjir\b|\banjay\b|\bbuset\b|\bwanjir\b", 2.0, None), (r"\bgila\b|\bgilak\b|\bparah\b", 1.5, None),
    (r"\bmantap\b|\bmantul\b|\bkeren\b", 1.0, None), (r"\bwtf\b|\bomg\b|\bholy\b|\blet'?s go\b", 1.5, None),
    (r"\bkill\b|\bbunuh\b|\bmati\b", 1.0, None), (r"\bawas\b|\btolong\b|\bkabur\b", 1.0, None),
]

GAME_TAGS = {
    "Mobile Legends": ["#mobilelegends", "#mlbb", "#mlbbindonesia", "#savage", "#mobilelegendsbangbang"],
    "PUBG Mobile": ["#pubgmobile", "#pubg", "#pubgm", "#chickendinner", "#pubgindonesia"],
    "Free Fire": ["#freefire", "#ff", "#booyah", "#freefireindonesia", "#garena"],
    "GTA V": ["#gta5", "#gtav", "#gtaroleplay", "#gtaonline", "#gta"],
    "Valorant": ["#valorant", "#valorantclips", "#ace", "#valorantindonesia", "#fps"],
    "Genshin Impact": ["#genshinimpact", "#genshin", "#hoyoverse", "#genshinindonesia", "#gaming"],
    "Lainnya": ["#gaming", "#gamer", "#gameplay", "#gamingclips", "#epic"],
}


def _zs(x):
    x = np.asarray(x, dtype="float32")
    if len(x) == 0:
        return x
    return (x - np.median(x)) / (x.std() + 1e-6)


def _smooth(x, n):
    if n <= 1 or len(x) == 0:
        return x
    k = np.ones(n, dtype="float32") / n
    return np.convolve(x, k, mode="same")


def _ffmpeg_pipe(ffmpeg, args, no_window):
    return subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error"] + args,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=no_window)


def audio_features(ffmpeg, video, nbins, no_window, progress=None):
    """Kenyaringan (RMS) & lonjakan suara (spectral flux) per 0,5 detik, dibaca bertahap (hemat RAM)."""
    sr = 8000
    per_bin = int(sr * BIN)
    frame = 256
    rms = np.zeros(nbins, dtype="float32")
    flux = np.zeros(nbins, dtype="float32")
    p = _ffmpeg_pipe(ffmpeg, ["-i", str(video), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"], no_window)
    block_bins = 120  # 60 detik sekali baca
    idx = 0
    prev_mag = None
    while idx < nbins:
        raw = p.stdout.read(per_bin * block_bins * 2)
        if not raw:
            break
        a = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
        nb = len(a) // per_bin
        if nb == 0:
            break
        a = a[: nb * per_bin]
        blk = a.reshape(nb, per_bin)
        rms[idx: idx + nb] = np.sqrt((blk ** 2).mean(axis=1) + 1e-9)[: max(0, nbins - idx)]
        fr = a[: (len(a) // frame) * frame].reshape(-1, frame) * np.hanning(frame).astype("float32")
        mag = np.abs(np.fft.rfft(fr, axis=1))
        if prev_mag is not None:
            first = np.maximum(0, mag[0] - prev_mag).sum()
        else:
            first = 0.0
        d = np.maximum(0, np.diff(mag, axis=0)).sum(axis=1)
        d = np.concatenate([[first], d])
        prev_mag = mag[-1]
        fpb = per_bin // frame
        d = d[: nb * fpb].reshape(nb, fpb)
        # ambil puncak dalam tiap bin (tembakan/ledakan = lonjakan singkat)
        vals = np.sort(d, axis=1)[:, -3:].mean(axis=1)
        flux[idx: idx + nb] = vals[: max(0, nbins - idx)]
        idx += nb
        if progress:
            progress(min(1.0, idx / nbins), "Menganalisis suara aksi...")
    p.stdout.close()
    p.wait()
    return rms, flux


def motion_features(ffmpeg, video, nbins, no_window, progress=None, hwaccel=True):
    """Seberapa banyak layar berubah per 0,5 detik (4 frame/detik, resolusi kecil)."""
    W, H = 96, 54
    fsize = W * H
    args = (["-hwaccel", "auto"] if hwaccel else []) + [
        "-i", str(video), "-an", "-vf", f"fps={int(1 / BIN * 2)},scale={W}:{H},format=gray",
        "-f", "rawvideo", "-"]
    p = _ffmpeg_pipe(ffmpeg, args, no_window)
    diffs = []
    prev = None
    count = 0
    total = nbins * 2
    while True:
        raw = p.stdout.read(fsize * 240)
        if not raw:
            break
        n = len(raw) // fsize
        frames = np.frombuffer(raw[: n * fsize], dtype=np.uint8).reshape(n, H, W).astype("int16")
        if prev is not None:
            frames = np.concatenate([prev[None], frames])
        d = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
        if prev is None:
            d = np.concatenate([[0.0], d])
        diffs.append(d)
        prev = frames[-1]
        count += n
        if progress:
            progress(min(1.0, count / max(1, total)), "Menganalisis gerakan layar...")
    p.stdout.close()
    p.wait()
    if not diffs:
        if hwaccel:  # beberapa komputer gagal dengan hwaccel -> ulangi tanpa
            return motion_features(ffmpeg, video, nbins, no_window, progress, hwaccel=False)
        return np.zeros(nbins, dtype="float32")
    d = np.concatenate(diffs).astype("float32")
    d = d[: (len(d) // 2) * 2].reshape(-1, 2).mean(axis=1)
    out = np.zeros(nbins, dtype="float32")
    out[: min(nbins, len(d))] = d[:nbins]
    # perpindahan adegan total (layar loading/menu) jangan dianggap aksi
    cap = np.percentile(out, 98) if len(out) else 0
    return np.minimum(out, cap)


def get_features(ffmpeg, video, duration, cdir, no_window, has_audio, progress=None):
    cfile = Path(cdir) / "game_features.npz"
    if cfile.exists():
        d = np.load(cfile)
        return d["rms"], d["flux"], d["motion"]
    nbins = max(1, int(duration / BIN))
    if has_audio:
        rms, flux = audio_features(ffmpeg, video, nbins, no_window,
                                   (lambda v, s: progress(v * 0.5, s)) if progress else None)
    else:
        rms = flux = np.zeros(nbins, dtype="float32")
    motion = motion_features(ffmpeg, video, nbins, no_window,
                             (lambda v, s: progress(0.5 + v * 0.5, s)) if progress else None)
    np.savez(cfile, rms=rms, flux=flux, motion=motion)
    return rms, flux, motion


def voice_hype(segments, nbins):
    """Skor dari announcer/streamer per bin + judul yang cocok."""
    hype = np.zeros(nbins, dtype="float32")
    labels = [None] * nbins
    best_w = np.zeros(nbins, dtype="float32")
    for s in segments:
        text = s["text"].lower()
        a = int(s["start"] / BIN)
        b = max(a + 1, int(s["end"] / BIN) + 1)
        sc = 0.0
        for pat, w, title in KEYWORDS:
            if re.search(pat, text):
                sc += w
                for k in range(a, min(b, nbins)):
                    if title and w > best_w[k]:
                        best_w[k] = w
                        labels[k] = title
        sc += 0.8 * text.count("!") + (0.5 if s["text"].isupper() and len(s["text"]) > 3 else 0)
        if sc:
            hype[a:min(b, nbins)] += sc
    return hype, labels


def snap_to_gap(t, segments, window=1.5):
    """Geser titik potong ke jeda antar kata terdekat supaya omongan tidak terpotong."""
    best, bestd = t, None
    for s in segments:
        for edge in (s["start"], s["end"]):
            d = abs(edge - t)
            if d <= window and (bestd is None or d < bestd):
                best, bestd = edge, d
    inside = [s for s in segments if s["start"] < best < s["end"]]
    return inside[0]["end"] if inside else best


def game_highlights(rms, flux, motion, segments, n_clips, min_len, max_len, duration, game="Lainnya"):
    nbins = len(rms)
    hype, labels = voice_hype(segments, nbins)
    raw = 0.35 * _zs(flux) + 0.25 * _zs(rms) + 0.30 * _zs(motion) + 0.6 * hype
    short = _smooth(raw, 4)          # momen (2 detik)
    sustained = _smooth(raw, 20)     # rangkaian aksi (10 detik), mis. teamfight
    score = 0.6 * short + 0.4 * sustained
    if not len(score):
        return []
    hi_thr = np.median(score) + score.std()
    L = (min_len + max_len) / 2
    avail = score.copy()
    clips = []
    peak_vals = []
    while len(clips) < n_clips:
        p = int(np.argmax(avail))
        if not np.isfinite(avail[p]) or avail[p] == -np.inf:
            break
        # cari awal & akhir rangkaian aksi di sekitar puncak
        act_thr = np.median(score) + 0.5 * score.std()
        on = p
        while on > 0 and short[on - 1] > act_thr and (p - on) * BIN < max_len:
            on -= 1
        off = p
        while off < nbins - 1 and short[off + 1] > act_thr and (off - on) * BIN < max_len:
            off += 1
        # mulai ~4 detik sebelum aksi (build-up), selesai ~2 detik setelah aksi reda
        start = max(0.0, on * BIN - 4.0)
        end = min(duration, off * BIN + 2.0)
        if end - start > max_len:  # aksi terlalu panjang -> fokus di sekitar puncak
            start = max(0.0, p * BIN - 0.6 * max_len)
            end = min(duration, start + max_len)
        while end - start < min(min_len, duration):  # terlalu pendek -> tambah konteks
            if start > 0:
                start = max(0.0, start - 1.0)
            if end - start < min_len and end < duration:
                end = min(duration, end + 1.0)
            if start <= 0 and end >= duration:
                break
        if segments:
            start = max(0.0, snap_to_gap(start, segments))
            end = min(duration, snap_to_gap(end, segments))
        if end - start >= min(min_len, duration) * 0.8 and all(end <= c["start"] or start >= c["end"] for c in clips):
            a, b = int(start / BIN), int(end / BIN)
            lab = next((labels[i] for i in range(a, min(b, nbins)) if labels[i]), None)
            # pilih label dengan bobot tertinggi di rentang klip
            lab_counts = {}
            for i in range(a, min(b, nbins)):
                if labels[i]:
                    lab_counts[labels[i]] = lab_counts.get(labels[i], 0) + 1
            if lab_counts:
                lab = max(lab_counts, key=lambda x: next((w for _, w, t in KEYWORDS if t == x), 0))
            clips.append({"start": start, "end": end, "peak": float(avail[p]), "label": lab})
            peak_vals.append(float(avail[p]))
        # tandai area ini supaya tidak terpilih lagi
        a = max(0, int((start - 2) / BIN))
        b = min(nbins, int((end + 2) / BIN) + 1)
        avail[a:b] = -np.inf
        avail[max(0, p - 4):p + 5] = -np.inf
        if np.all(~np.isfinite(avail)):
            break
    if not clips:
        return []
    hi, lo = max(peak_vals), min(peak_vals)
    tags = GAME_TAGS.get(game, GAME_TAGS["Lainnya"])
    out = []
    for i, c in enumerate(clips, 1):
        pct = 99 if hi == lo else int(55 + 44 * (c["peak"] - lo) / (hi - lo))
        title = c["label"] or ("MOMEN EPIC " + (game.upper() if game != "Lainnya" else "")).strip()
        out.append({"start": c["start"], "end": c["end"], "title": title, "score": pct,
                    "caption": f"{title.title()} {'di ' + game if game != 'Lainnya' else ''} 🔥".replace("  ", " "),
                    "hashtags": tags + ["#fyp", "#viral"]})
    return out


def facecam_box(video, w, h, duration, cv2_face):
    """Cari posisi facecam streamer (wajah kecil yang posisinya tetap). Kembalikan (x, y, cw, ch) atau None."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    hits = []
    samples = 24
    for i in range(samples):
        t = duration * (i + 0.5) / samples
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        scale = 640 / frame.shape[1]
        small = cv2.resize(frame, (640, int(frame.shape[0] * scale)))
        gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        faces = cv2_face.detectMultiScale(gray, 1.1, 6, minSize=(24, 24))
        if len(faces):
            x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
            hits.append([(x + fw / 2) / scale, (y + fh / 2) / scale, fw / scale, fh / scale])
    cap.release()
    if len(hits) < samples * 0.35:
        return None
    hits = np.array(hits)
    cx, cy, fw, fh = np.median(hits, axis=0)
    if np.std(hits[:, 0]) > 0.08 * w or np.std(hits[:, 1]) > 0.08 * h:
        return None  # wajah berpindah-pindah -> bukan facecam tetap
    ratio = 1080 / 640
    ch = min(h, fh * 3.0)
    cw = ch * ratio
    if cw > w * 0.6:  # facecam jangan sampai mengambil separuh layar
        cw = w * 0.6
        ch = cw / ratio
    x = int(min(max(0, cx - cw / 2), w - cw))
    y = int(min(max(0, cy - ch / 2), h - ch))
    return x, y, int(cw) // 2 * 2, int(ch) // 2 * 2


def loudness_track(ffmpeg, video, cdir, no_window, step=0.1):
    """Kenyaringan (dB) tiap 0,1 detik, untuk 'hapus jeda' yang hanya membuang bagian benar-benar hening."""
    cfile = Path(cdir) / "loudness.npy"
    if cfile.exists():
        return np.load(cfile)
    sr = 8000
    per = int(sr * step)
    p = _ffmpeg_pipe(ffmpeg, ["-i", str(video), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"], no_window)
    out = []
    while True:
        raw = p.stdout.read(per * 600 * 2)
        if not raw:
            break
        a = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
        n = len(a) // per
        if n == 0:
            break
        blk = a[: n * per].reshape(n, per)
        out.append(20 * np.log10(np.sqrt((blk ** 2).mean(axis=1)) + 1e-6))
    p.stdout.close()
    p.wait()
    db = np.concatenate(out) if out else np.zeros(1, dtype="float32")
    np.save(cfile, db.astype("float32"))
    return db


def quiet_mask(db):
    """True = hening. Ambang menyesuaikan dengan noise dasar video."""
    if len(db) < 10:
        return np.zeros(len(db), dtype=bool)
    floor = np.percentile(db, 10)
    thr = min(max(floor + 8.0, -50.0), -28.0)
    return db < thr
