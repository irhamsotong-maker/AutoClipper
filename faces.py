"""
Detektor wajah: YuNet (model deep learning OpenCV, jauh lebih akurat) dengan cadangan Haar.
Model YuNet (MIT License, opencv_zoo) ada di folder models/.
"""
from pathlib import Path

MODEL = Path(__file__).resolve().parent / "models" / "face_detection_yunet_2023mar.onnx"


class FaceDetector:
    def __init__(self, score=0.75):
        import cv2
        self.cv2 = cv2
        self.yunet = None
        self.haar = None
        if MODEL.exists() and hasattr(cv2, "FaceDetectorYN"):
            try:
                self.yunet = cv2.FaceDetectorYN.create(str(MODEL), "", (320, 320), score, 0.3, 50)
            except Exception as e:
                print("YuNet gagal dimuat, pakai Haar:", e)
        if self.yunet is None:
            self.haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        self.name = "YuNet" if self.yunet is not None else "Haar"

    def detect(self, bgr, width=640):
        """Kembalikan daftar (x, y, w, h) dalam koordinat gambar asli."""
        cv2 = self.cv2
        h0, w0 = bgr.shape[:2]
        sc = width / w0
        small = cv2.resize(bgr, (width, int(h0 * sc)))
        out = []
        if self.yunet is not None:
            self.yunet.setInputSize((small.shape[1], small.shape[0]))
            _, faces = self.yunet.detect(small)
            if faces is not None:
                for f in faces:
                    x, y, w, h = f[:4]
                    if w > 8 and h > 8:
                        out.append((x / sc, y / sc, w / sc, h / sc))
        else:
            gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
            for (x, y, w, h) in self.haar.detectMultiScale(gray, 1.1, 5, minSize=(22, 22)):
                out.append((x / sc, y / sc, w / sc, h / sc))
        return out


_DET = None


def get_detector():
    global _DET
    if _DET is None:
        _DET = FaceDetector()
    return _DET
