"""Max's eyes: recognise who is in front of him, fully on this Mac.

Camera frames come straight from the Reachy Mini Camera (AVFoundation). Faces are found with
YuNet and compared with SFace embeddings (both OpenCV Zoo models, in models/). Known faces are
stored only as numeric embeddings in data/max.db (max/memory.py) — no photos are kept.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import cv2
import numpy as np

from . import config

ROOT = Path(__file__).resolve().parent.parent
DETECTOR = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
RECOGNIZER = ROOT / "models" / "face_recognition_sface_2021dec.onnx"
OLD_NPZ = ROOT / "data" / "faces.npz"   # pre-database storage, imported once
MATCH = 0.40        # cosine similarity needed to call it a match (SFace's own cut-off is 0.363)
WORK_WIDTH = 960    # frames are shrunk to this width before detection (fast, still plenty)


class Eyes:
    """Max's eyes: a background camera reader plus YuNet face detection and SFace recognition."""
    def __init__(self, camera_index: int = 0):
        self._cap = cv2.VideoCapture(camera_index, cv2.CAP_AVFOUNDATION)
        if not self._cap.isOpened():
            raise RuntimeError("couldn't open the Reachy Mini Camera")
        self._frame: np.ndarray | None = None
        self._frame_t = 0.0
        self._lock = threading.Lock()
        self._net_lock = threading.Lock()   # the OpenCV nets are not thread-safe
        self.last_brightness = 0.0
        self._det = cv2.FaceDetectorYN.create(str(DETECTOR), "", (320, 320), 0.7, 0.3, 50)
        self._rec = cv2.FaceRecognizerSF.create(str(RECOGNIZER), "")
        self.known: dict[str, list[np.ndarray]] = self._load()
        threading.Thread(target=self._grab_loop, daemon=True).start()

    # --- camera ----------------------------------------------------------------
    def _grab_loop(self) -> None:
        """Keep the newest camera frame (shrunk to WORK_WIDTH) in memory."""
        while True:
            ok, f = self._cap.read()
            if ok:
                h, w = f.shape[:2]
                if w > WORK_WIDTH:
                    f = cv2.resize(f, (WORK_WIDTH, int(h * WORK_WIDTH / w)))
                with self._lock:
                    self._frame, self._frame_t = f, time.time()
            else:
                time.sleep(0.05)

    def frame(self) -> np.ndarray | None:
        """A copy of the newest frame, or None if the camera has gone quiet for 2 s."""
        with self._lock:
            if self._frame is None or time.time() - self._frame_t > 2:
                return None
            return self._frame.copy()

    def find_face(self):
        """Fast, detection only (no recognition): where is the biggest face?

        Returns (x, y, age): face centre as fractions of the image (0..1, left/top = 0) and how
        many seconds old the frame is; or None if no face. Used ~10x a second to follow you.
        """
        with self._lock:
            f, t = self._frame, self._frame_t
        if f is None or time.time() - t > 2:
            return None
        if t == getattr(self, "_ff_t", None):
            return self._ff_last          # same frame as last time
        with self._net_lock:
            g = self._brighten(f)
            h, w = g.shape[:2]
            self._det.setInputSize((w, h))
            _, dets = self._det.detect(g)
        out = None
        if dets is not None and len(dets):
            d = max(dets, key=lambda d: d[2] * d[3])
            out = ((d[0] + d[2] / 2) / w, (d[1] + d[3] / 2) / h)
        self._ff_t, self._ff_last = t, (None if out is None else (*out, time.time() - t))
        return None if out is None else (*out, time.time() - t)

    # --- faces -------------------------------------------------------------------
    @staticmethod
    def _brighten(f: np.ndarray) -> np.ndarray:
        """Lift dark frames (the robot camera under-exposes indoors) so faces can be found."""
        mean = float(f.mean())
        if mean >= 90:
            return f
        gamma = max(0.35, np.log(110 / 255) / np.log(max(mean, 1) / 255))
        lut = (np.linspace(0, 1, 256) ** gamma * 255).astype(np.uint8)
        f = cv2.LUT(f, lut)
        lab = cv2.cvtColor(f, cv2.COLOR_BGR2LAB)
        lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[..., 0])
        return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

    def _faces(self, f: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
        """Return [(detection_row, embedding)] for every face, biggest first."""
        with self._net_lock:
            return self._faces_unlocked(f)

    def _faces_unlocked(self, f: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
        """Detect faces and compute their embeddings (call with _net_lock held)."""
        self.last_brightness = float(f.mean())
        f = self._brighten(f)
        h, w = f.shape[:2]
        self._det.setInputSize((w, h))
        _, dets = self._det.detect(f)
        if dets is None:
            return []
        dets = sorted(dets, key=lambda d: d[2] * d[3], reverse=True)
        out = []
        for d in dets:
            crop = self._rec.alignCrop(f, d)
            emb = self._rec.feature(crop).flatten()
            out.append((d, emb / np.linalg.norm(emb)))
        return out

    def _match(self, emb: np.ndarray) -> tuple[str | None, float]:
        """Best known name for an embedding, if it's similar enough."""
        best, best_s = None, 0.0
        for name, embs in self.known.items():
            s = float(max(np.dot(e, emb) for e in embs))
            if s > best_s:
                best, best_s = name, s
        return (best, best_s) if best_s >= MATCH else (None, best_s)

    def look(self) -> list[dict]:
        """Who is visible right now: [{'name': str|None, 'score', 'size', 'x'}], biggest face first.

        'x' is the face centre across the image, 0 = left edge, 1 = right edge.
        """
        f = self.frame()
        if f is None:
            return []
        people = []
        for d, emb in self._faces(f):
            name, score = self._match(emb)
            people.append({"name": name, "score": round(score, 2),
                           "size": float(d[2] / f.shape[1]), "x": float((d[0] + d[2] / 2) / f.shape[1])})
        return people

    # --- learning faces ----------------------------------------------------------
    def enroll(self, name: str, seconds: float = 5.0) -> int:
        """Collect embeddings of the one face in view for a few seconds; return how many."""
        got: list[np.ndarray] = []
        end = time.time() + seconds
        last = None
        while time.time() < end:
            f = self.frame()
            if f is not None and f is not last:
                faces = self._faces(f)
                if faces:
                    got.append(faces[0][1])   # biggest face = the person right in front
                last = f
            time.sleep(0.15)
        if len(got) >= 3:
            self.known[name] = (self.known.get(name, []) + got)[-60:]
            self._save()
        return len(got)

    def forget(self, name: str) -> bool:
        """Delete a person's face prints; True if they were known."""
        if self.known.pop(name, None) is None:
            return False
        self._save()
        return True

    def _load(self) -> dict[str, list[np.ndarray]]:
        """Known faces from Max's memory database (importing an old data/faces.npz once)."""
        from .memory import get_memory
        mem = get_memory()
        mem.import_npz("face", OLD_NPZ)
        return mem.load_prints("face")

    def _save(self) -> None:
        """Store known faces in Max's memory database."""
        from .memory import get_memory
        get_memory().save_prints("face", {k: v for k, v in self.known.items() if v})


def describe(people: list[dict]) -> str:
    """One line for the brain about who the camera sees."""
    if not people:
        return "[Camera: no face visible right now, so you can't tell who is speaking.]"
    main = people[0]
    who = main["name"] or "someone you don't recognise"
    others = [p["name"] or "an unrecognised person" for p in people[1:]]
    extra = f" Also in view: {', '.join(others)}." if others else ""
    note = "" if main["name"] else f" Don't assume they are {config.OWNER}."
    return f"[Camera: the person in front of you is {who}.{extra}{note}]"
