"""
Analisis tata letak layar (sekali per video, hasilnya di-cache):
  - content : area yang benar-benar bergerak (jendela game) -> tab browser, taskbar,
              dan bagian layar yang diam dibuang.
  - facecam : kotak facecam streamer = wajah yang POSISINYA TETAP di banyak frame.
              Wajah yang berpindah-pindah (karakter game, thumbnail, poster) diabaikan.
  - person  : True kalau wajah tetapnya besar (video orang bicara / podcast).
"""
import json
from pathlib import Path

import numpy as np

SAMPLES = 40


def _even(v):
    return int(v) // 2 * 2


def analyze(video, w, h, duration, detector, cdir=None):
    cfile = Path(cdir) / "scene.json" if cdir else None
    if cfile and cfile.exists():
        try:
            d = json.loads(cfile.read_text())
            if d.get("v") == 4:
                return d
        except Exception:
            pass
    import cv2
    cap = cv2.VideoCapture(str(video))
    smalls, dets = [], []
    for i in range(SAMPLES):
        t = duration * (0.02 + 0.96 * (i + 0.5) / SAMPLES)
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        fh_, fw_ = frame.shape[:2]
        if not w or not h:
            w, h = fw_, fh_
        sc = 640 / fw_
        small = cv2.resize(frame, (640, int(fh_ * sc)))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        smalls.append(cv2.resize(gray, (160, int(gray.shape[0] * 160 / 640))))
        for (x, y, fw, fh) in detector.detect(frame):
            dets.append((len(smalls) - 1, x + fw / 2, y + fh / 2, fw, fh))
    cap.release()
    result = {"content": None, "facecam": None, "person": False, "face_w": 0, "v": 4}
    if len(smalls) < 5:
        return result
    nframes = len(smalls)

    # ---------- area yang bergerak ----------
    stack = np.stack(smalls).astype("float32")
    std = stack.std(axis=0)
    mask = std > 10
    rows = np.convolve(mask.mean(axis=1), np.ones(3) / 3, "same")
    cols = np.convolve(mask.mean(axis=0), np.ones(3) / 3, "same")
    ry = np.where(rows > 0.04)[0]
    rx = np.where(cols > 0.04)[0]
    if len(ry) and len(rx):
        sy, sx = h / stack.shape[1], w / stack.shape[2]
        y0, y1 = ry[0] * sy, (ry[-1] + 1) * sy
        x0, x1 = rx[0] * sx, (rx[-1] + 1) * sx
        mx, my = 0.01 * w, 0.01 * h
        x0, y0 = max(0, x0 - mx), max(0, y0 - my)
        x1, y1 = min(w, x1 + mx), min(h, y1 + my)
        area = (x1 - x0) * (y1 - y0) / (w * h)
        if 0.25 < area < 0.92:
            result["content"] = [_even(x0), _even(y0), _even(x1 - x0), _even(y1 - y0)]

    # ---------- kelompokkan wajah berdasarkan posisi ----------
    clusters = []  # tiap cluster: list deteksi
    for d in dets:
        placed = False
        for c in clusters:
            cx = np.median([e[1] for e in c])
            cy = np.median([e[2] for e in c])
            cw_ = np.median([e[3] for e in c])
            if abs(d[1] - cx) < 0.06 * w and abs(d[2] - cy) < 0.06 * h and 0.6 < d[3] / cw_ < 1.6:
                c.append(d)
                placed = True
                break
        if not placed:
            clusters.append([d])
    best = None
    for c in clusters:
        frames = len({e[0] for e in c})
        if frames < max(4, 0.3 * nframes):
            continue
        xs = np.array([e[1] for e in c])
        ys = np.array([e[2] for e in c])
        if xs.std() > 0.035 * w or ys.std() > 0.035 * h:
            continue
        # gambar wajah yang diam (thumbnail/poster) bukan facecam: facecam asli selalu berubah sedikit
        fidx = sorted({e[0] for e in c})
        sx_, sy_ = stack.shape[2] / w, stack.shape[1] / h
        cx_, cy_ = np.median(xs) * sx_, np.median(ys) * sy_
        r = max(2, int(np.median([e[3] for e in c]) * sx_ / 2))
        patch = stack[fidx, max(0, int(cy_) - r):int(cy_) + r, max(0, int(cx_) - r):int(cx_) + r]
        if patch.size == 0 or patch.std(axis=0).mean() < 2.0:
            continue
        if best is None or frames > best[0]:
            best = (frames, c)
    if best:
        c = best[1]
        cx, cy = float(np.median([e[1] for e in c])), float(np.median([e[2] for e in c]))
        fw, fh = float(np.median([e[3] for e in c])), float(np.median([e[4] for e in c]))
        result["face_w"] = fw
        result["face"] = [cx, cy, fw, fh]
        if fw > 0.12 * w:  # wajah besar = video orang bicara
            result["person"] = True
        else:
            ratio = 1080 / 640
            ch = min(h, fh * 3.2)
            cw = ch * ratio
            if cw > w * 0.6:
                cw = w * 0.6
                ch = cw / ratio
            x = min(max(0, cx - cw / 2), w - cw)
            y = min(max(0, cy - ch / 2), h - ch)
            result["facecam"] = [_even(x), _even(y), _even(cw), _even(ch)]
            # area game = bagian yang bergerak, tanpa facecam
            m2 = mask.copy()
            sx2, sy2 = stack.shape[2] / w, stack.shape[1] / h
            m2[max(0, int(y * sy2) - 1):int((y + ch) * sy2) + 2, max(0, int(x * sx2) - 1):int((x + cw) * sx2) + 2] = False
            r2 = np.convolve(m2.mean(axis=1), np.ones(3) / 3, "same")
            c2 = np.convolve(m2.mean(axis=0), np.ones(3) / 3, "same")
            ry2, rx2 = np.where(r2 > 0.06)[0], np.where(c2 > 0.06)[0]
            if len(ry2) and len(rx2):
                gx0, gx1 = rx2[0] / sx2, (rx2[-1] + 1) / sx2
                gy0, gy1 = ry2[0] / sy2, (ry2[-1] + 1) / sy2
                if (gx1 - gx0) * (gy1 - gy0) > 0.15 * w * h:
                    result["game"] = [_even(gx0), _even(gy0), _even(gx1 - gx0), _even(gy1 - gy0)]
    if cfile:
        try:
            cfile.write_text(json.dumps(result))
        except Exception:
            pass
    return result


def region_with_facecam(scene, w, h):
    """Area yang dipotong dari layar: area bergerak (+ facecam kalau letaknya di luar)."""
    c = scene.get("content") or [0, 0, w, h]
    f = scene.get("facecam")
    x0, y0, x1, y1 = c[0], c[1], c[0] + c[2], c[1] + c[3]
    if f:
        x0, y0 = min(x0, f[0]), min(y0, f[1])
        x1, y1 = max(x1, f[0] + f[2]), max(y1, f[1] + f[3])
    return [_even(x0), _even(y0), _even(min(w, x1) - x0), _even(min(h, y1) - y0)]


def facecam_crop(scene, src_w, src_h, panel_w, panel_h, off_x=0, off_y=0, face_pos=0.55, zoom=3.2):
    """Kotak potong facecam untuk panel berukuran panel_w x panel_h.
    Wajah diletakkan sedikit di bawah tengah panel (face_pos) supaya tidak tertutup tab atas TikTok."""
    f = scene.get("face")
    if not f:
        fc = scene.get("facecam")
        if not fc:
            return None
        f = [fc[0] + fc[2] / 2, fc[1] + fc[3] / 2, fc[3] / 3.2, fc[3] / 3.2]
    cx, cy, fw, fh = f[0] - off_x, f[1] - off_y, f[2], f[3]
    ratio = panel_w / panel_h
    ch = min(src_h, fh * zoom * max(1.0, (panel_h / panel_w) / (640 / 1080)) ** 0.5)
    cw = ch * ratio
    if cw > src_w * 0.6:
        cw = src_w * 0.6
        ch = cw / ratio
    if ch > src_h:
        ch = src_h
        cw = ch * ratio
    x = min(max(0, cx - cw / 2), src_w - cw)
    y = min(max(0, cy - face_pos * ch), src_h - ch)
    return [_even(x), _even(y), _even(cw), _even(ch)]
