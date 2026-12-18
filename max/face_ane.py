"""Face detection (YuNet) and recognition (SFace) on Apple's Neural Engine, via onnxruntime + CoreML.

Same ONNX models as OpenCV's FaceDetectorYN / FaceRecognizerSF and drop-in replacements for them
(detect(), alignCrop(), feature()), but the network runs on the Neural Engine: ~1 ms of CPU per
frame instead of ~15-20 ms. Elsewhere (Linux, no CoreML) onnxruntime falls back to the CPU.

The detector model has a fixed 640x640 input. Shrinking a 960-wide frame to fit would make a face
across the room too small to find, so the frame is covered with full-resolution 640x640 tiles
(two for 960x540, overlapping) and the detections are merged.
"""
from __future__ import annotations

import cv2
import numpy as np

TILE = 640
STRIDES = (8, 16, 32)


def _session(path: str):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    so.log_severity_level = 3                 # the models' "initializer in graph inputs" warnings
    providers = ["CPUExecutionProvider"]
    if "CoreMLExecutionProvider" in ort.get_available_providers():
        providers.insert(0, ("CoreMLExecutionProvider", {"MLComputeUnits": "CPUAndNeuralEngine"}))
    return ort.InferenceSession(path, so, providers=providers)


class AneDetector:
    """Drop-in for cv2.FaceDetectorYN: detect(bgr) -> (1, rows of x, y, w, h, 5 landmarks, score)."""

    def __init__(self, model: str, score: float = 0.7, nms: float = 0.3, top_k: int = 50):
        self.s = _session(model)
        self.inp = self.s.get_inputs()[0].name
        self.outs = [o.name for o in self.s.get_outputs()]
        self.score, self.nms, self.top_k = score, nms, top_k
        # Grid cell coordinates per stride (same for every tile).
        self._grid = {}
        for st in STRIDES:
            n = TILE // st
            r, c = np.divmod(np.arange(n * n), n)
            self._grid[st] = (c.astype(np.float32), r.astype(np.float32))

    def setInputSize(self, size) -> None:     # noqa: N802  (OpenCV's name) - any size works here
        pass

    def _tiles(self, w: int, h: int) -> list[tuple[int, int]]:
        xs = [0] if w <= TILE else list(range(0, w - TILE, TILE // 2)) + [w - TILE]
        ys = [0] if h <= TILE else list(range(0, h - TILE, TILE // 2)) + [h - TILE]
        return [(x, y) for y in ys for x in xs]

    def _run_tile(self, img: np.ndarray) -> np.ndarray:
        """Raw detections (score-filtered, before NMS) for one tile, in tile coordinates."""
        h, w = img.shape[:2]
        pad = np.zeros((TILE, TILE, 3), np.uint8)
        pad[:h, :w] = img
        blob = pad.transpose(2, 0, 1)[None].astype(np.float32)       # BGR, 0..255, like OpenCV
        o = dict(zip(self.outs, self.s.run(self.outs, {self.inp: blob})))
        rows = []
        for st in STRIDES:
            cls = np.clip(o[f"cls_{st}"][0, :, 0], 0, 1)
            obj = np.clip(o[f"obj_{st}"][0, :, 0], 0, 1)
            score = np.sqrt(cls * obj)
            keep = np.nonzero(score >= self.score)[0]
            if not len(keep):
                continue
            c, r = self._grid[st][0][keep], self._grid[st][1][keep]
            b = o[f"bbox_{st}"][0, keep]
            k = o[f"kps_{st}"][0, keep]
            cx, cy = (c + b[:, 0]) * st, (r + b[:, 1]) * st
            bw, bh = np.exp(b[:, 2]) * st, np.exp(b[:, 3]) * st
            kx = (k[:, 0::2] + c[:, None]) * st
            ky = (k[:, 1::2] + r[:, None]) * st
            kps = np.stack([kx, ky], axis=2).reshape(len(keep), 10)
            rows.append(np.column_stack([cx - bw / 2, cy - bh / 2, bw, bh, kps, score[keep]]))
        return np.concatenate(rows) if rows else np.zeros((0, 15), np.float32)

    def detect(self, img: np.ndarray):
        h, w = img.shape[:2]
        found = []
        for x0, y0 in self._tiles(w, h):
            d = self._run_tile(img[y0:y0 + TILE, x0:x0 + TILE])
            if len(d):
                d[:, [0, 4, 6, 8, 10, 12]] += x0
                d[:, [1, 5, 7, 9, 11, 13]] += y0
                found.append(d)
        if not found:
            return 1, None
        d = np.concatenate(found)
        keep = cv2.dnn.NMSBoxes(d[:, :4].tolist(), d[:, 14].tolist(), self.score, self.nms, top_k=self.top_k)
        if len(keep) == 0:
            return 1, None
        return 1, d[np.array(keep).flatten()].astype(np.float32)


class AneRecognizer:
    """Drop-in for cv2.FaceRecognizerSF: alignCrop() (OpenCV, cheap) + feature() on the Neural Engine."""

    def __init__(self, model: str):
        self._cv = cv2.FaceRecognizerSF.create(model, "")     # only for alignCrop
        self.s = _session(model)
        self.inp = self.s.get_inputs()[0].name

    def alignCrop(self, img: np.ndarray, det: np.ndarray) -> np.ndarray:     # noqa: N802
        return self._cv.alignCrop(img, det)

    def feature(self, crop: np.ndarray) -> np.ndarray:
        blob = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None].astype(np.float32)
        return self.s.run(None, {self.inp: blob})[0]
