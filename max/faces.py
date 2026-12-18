"""Max's eyes: recognise who is in front of him, fully on this Mac.

Camera frames come straight from the Reachy Mini Camera (AVFoundation). Faces are found with
YuNet and compared with SFace embeddings (both OpenCV Zoo models, in models/). Known faces are
stored only as numeric embeddings in data/max.db (max/memory.py) — no photos are kept.
"""
from __future__ import annotations

import sys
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
# A face that doesn't match is only called a stranger when the view was good enough to judge:
# turned sideways or tiny (far away) faces score low even for people Max knows.
TURNED = 0.30       # nose offset from between the eyes, in eye-distances: beyond this the head is turned
TURNED_DEG = 30     # with Apple Vision: head turned more than this (degrees) = not a good look
MIN_FACE_PX = 40    # narrower than this (in a 960-wide frame) is too small to judge
WORK_WIDTH = 960    # frames are kept at this width (recognition works on these)
DETECT_WIDTH = 960  # full width: at 480 a face across the room (~20 px) became too small to find

# OpenCV spreads every small step over all cores by default; on images this size the thread
# hand-offs cost more than the work (measured: 2 threads doubled the CPU), so use one.
cv2.setNumThreads(1)


class Eyes:
    """Max's eyes: a background camera reader plus YuNet face detection and SFace recognition."""
    def __init__(self, camera_index: int = 0):
        self._camera_index = camera_index
        self._gst = None
        self._cap = None
        self._frame: np.ndarray | None = None
        self._frame_t = 0.0
        self._lock = threading.Lock()
        self._net_lock = threading.Lock()   # the OpenCV nets are not thread-safe
        self.last_brightness = 0.0
        self._det = self._rec = None
        if getattr(config, "FACE_NEURAL_ENGINE", False):
            try:   # same models on Apple's Neural Engine: ~4x less CPU, identical results
                from .face_ane import AneDetector, AneRecognizer
                self._det = AneDetector(str(DETECTOR), 0.7, 0.3, 50)
                self._rec = AneRecognizer(str(RECOGNIZER))
                print("[faces] running on the Neural Engine")
            except Exception as e:
                print(f"[faces] Neural Engine unavailable ({e}); using OpenCV")
                self._det = self._rec = None
        # Following people: Apple Vision (faces + upper bodies + head angle) when available.
        self._vision = None
        if getattr(config, "FACE_VISION", False) and sys.platform == "darwin":
            try:
                from .face_vision import VisionFinder
                self._vision = VisionFinder()
                print("[faces] following with Apple Vision (faces + bodies)")
            except Exception as e:
                print(f"[faces] Apple Vision unavailable ({e}); following with YuNet")
        if self._det is None:
            self._det = cv2.FaceDetectorYN.create(str(DETECTOR), "", (320, 320), 0.7, 0.3, 50)
            self._rec = cv2.FaceRecognizerSF.create(str(RECOGNIZER), "")
        self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        self._luts: dict[float, np.ndarray] = {}
        self.known: dict[str, list[np.ndarray]] = self._load()
        if not (config.CAMERA_GSTREAMER and self._start_gst()):
            self._cap_lock = threading.Lock()
            self._cap = cv2.VideoCapture(camera_index, cv2.CAP_AVFOUNDATION)
            if not self._cap.isOpened():
                raise RuntimeError("couldn't open the Reachy Mini Camera")
            print("[camera] OpenCV reader (60 frames/s)", flush=True)
            threading.Thread(target=self._grab_loop, daemon=True).start()

    # --- camera ----------------------------------------------------------------
    def _start_gst(self) -> bool:
        """Read the camera with GStreamer: the camera only streams 1080p at 60 frames/s, and
        OpenCV's macOS reader can't change that, costing ~33% of a core just to keep up.
        GStreamer drops to CAMERA_FPS and scales to WORK_WIDTH before Python sees a frame
        (~22%). Returns False (caller falls back to OpenCV) if no frame arrives within 3 s."""
        try:
            import gi
            gi.require_version("Gst", "1.0")
            gi.require_version("GstApp", "1.0")
            from gi.repository import Gst, GstApp  # noqa: F401  (GstApp adds try_pull_sample)
            Gst.init(None)
            h = WORK_WIDTH * 9 // 16
            src = (f"avfvideosrc device-index={self._camera_index} ! "
                   "video/x-raw,width=1920,height=1080,framerate=60/1,format=NV12"
                   if sys.platform == "darwin" else
                   f"v4l2src device=/dev/video{self._camera_index} ! video/x-raw,width=1920,height=1080")
            pipe = Gst.parse_launch(
                f"{src} ! videorate drop-only=true ! video/x-raw,framerate={config.CAMERA_FPS}/1 ! "
                f"videoscale ! video/x-raw,width={WORK_WIDTH},height={h} ! videoconvert ! "
                "video/x-raw,format=BGR ! appsink name=sink max-buffers=1 drop=true sync=false")
            self._gst, self._gst_sink, self._Gst = pipe, pipe.get_by_name("sink"), Gst
            pipe.set_state(Gst.State.PLAYING)
            threading.Thread(target=self._gst_loop, daemon=True).start()
            end = time.time() + 3
            while time.time() < end:
                if self._frame is not None:
                    print(f"[camera] GStreamer reader ({config.CAMERA_FPS} frames/s)", flush=True)
                    return True
                time.sleep(0.05)
            raise RuntimeError("no frames within 3 s")
        except Exception as e:
            print(f"[camera] GStreamer reader unavailable ({e}); using OpenCV", flush=True)
            if self._gst is not None:
                self._gst.set_state(self._Gst.State.NULL)
            self._gst = None
            return False

    # Camera sleep: with nobody around, the stream is stopped (0% CPU instead of ~20%). Speech
    # wakes it (body.py, from the mic array); the first frame is back in ~0.3 s.
    @property
    def camera_awake(self) -> bool:
        if getattr(self, "_off", False):
            return False
        return self._gst is None or getattr(self, "_awake", True)

    # Camera OFF (naps): the device itself is released, so nothing is captured at all and the
    # camera's light goes out. Only camera_on() brings it back; speech can't wake it.
    def camera_off(self) -> None:
        """Release the camera device. Called from the main thread: AVFoundation objects made on a
        background thread without an autorelease pool are never freed (~8 MB/s leak)."""
        self._off = True
        if self._gst is not None:
            self._gst.set_state(self._Gst.State.NULL)
            self._awake = False
        else:
            with self._cap_lock:                 # the reader thread isn't mid-read
                if self._cap is not None:
                    self._cap.release()
                    self._cap = None
        with self._lock:
            self._frame = None
        print("   📷 camera off", flush=True)

    def camera_on(self) -> None:
        if self._gst is not None:
            self._awake = True
            self._gst.set_state(self._Gst.State.PLAYING)
        else:
            with self._cap_lock:
                cap = cv2.VideoCapture(self._camera_index, cv2.CAP_AVFOUNDATION)
                if cap.isOpened():
                    self._cap = cap
                else:
                    print("   ⚠️  camera didn't reopen", flush=True)
        self._off = False
        print("   📷 camera on", flush=True)

    def sleep_camera(self) -> None:
        """Stop the camera stream (GStreamer reader only; a no-op with the OpenCV fallback)."""
        if self._gst is not None and self.camera_awake:
            self._gst.set_state(self._Gst.State.READY)
            self._awake = False
            print("   📷 camera resting (nobody around)", flush=True)

    def wake_camera(self) -> None:
        """Restart the camera stream if it was resting (never while switched off)."""
        if getattr(self, "_off", False):
            return
        if self._gst is not None and not self.camera_awake:
            self._awake = True
            self._gst.set_state(self._Gst.State.PLAYING)

    def _fresh_frame(self, wait: float = 0.8) -> np.ndarray | None:
        """Wake the camera if needed and return a frame taken from now on (or the newest one)."""
        if getattr(self, "_off", False):
            return None
        if self.camera_awake:
            return self.frame()
        t0 = time.time()
        self.wake_camera()
        while time.time() - t0 < wait:
            with self._lock:
                if self._frame is not None and self._frame_t > t0:
                    return self._frame.copy()
            time.sleep(0.02)
        return self.frame()

    def _gst_loop(self) -> None:
        """Keep the newest GStreamer frame in memory."""
        Gst, sink = self._Gst, self._gst_sink
        while self._gst is not None:
            sample = sink.try_pull_sample(Gst.SECOND)
            if sample is None:
                continue
            buf, st = sample.get_buffer(), sample.get_caps().get_structure(0)
            ok, info = buf.map(Gst.MapFlags.READ)
            if not ok:
                continue
            try:
                f = np.ndarray((st.get_value("height"), st.get_value("width"), 3), np.uint8, info.data).copy()
            finally:
                buf.unmap(info)
            with self._lock:
                self._frame, self._frame_t = f, time.time()

    def _grab_loop(self) -> None:
        """Keep the newest camera frame (shrunk to WORK_WIDTH) in memory (OpenCV fallback)."""
        try:
            from objc import autorelease_pool     # frees AVFoundation's per-frame objects
        except ImportError:
            import contextlib
            autorelease_pool = contextlib.nullcontext
        while True:
            if getattr(self, "_off", False) or self._cap is None:   # napping (camera_off/on own it)
                time.sleep(0.2)
                continue
            with self._cap_lock, autorelease_pool():
                if self._cap is None:
                    continue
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
        h0, w0 = f.shape[:2]
        if w0 > DETECT_WIDTH:
            f = cv2.resize(f, (DETECT_WIDTH, h0 * DETECT_WIDTH // w0), interpolation=cv2.INTER_AREA)
        out = None
        if self._vision is not None:
            g = self._brighten(f)
            h, w = g.shape[:2]
            try:
                faces, bodies = self._vision.find(g)
            except Exception as e:
                print(f"[faces] Vision: {e}")
                faces, bodies = [], []
            self.track_overlay = {"t": t, "faces": [(v["x"] / w, v["y"] / h, v["w"] / w, v["h"] / h, v.get("yaw"))
                                                    for v in faces],
                                  "bodies": [(v["x"] / w, v["y"] / h, v["w"] / w, v["h"] / h) for v in bodies]}
            if faces:
                d = faces[0]
                self.last_face_t = time.time()       # a real face (not just a body) was in view
                out = ((d["x"] + d["w"] / 2) / w, (d["y"] + d["h"] / 2) / h)
            elif bodies:          # face turned away or too dark: aim at the head end of the body
                d = bodies[0]
                out = ((d["x"] + d["w"] / 2) / w, (d["y"] + 0.2 * d["h"]) / h)
        else:
            with self._net_lock:
                g = self._brighten(f)
                h, w = g.shape[:2]
                self._det.setInputSize((w, h))
                _, dets = self._det.detect(g)
            self.track_overlay = {"t": t, "bodies": [], "faces": [
                (float(d[0]) / w, float(d[1]) / h, float(d[2]) / w, float(d[3]) / h, None)
                for d in (dets if dets is not None else [])]}
            if dets is not None and len(dets):
                d = max(dets, key=lambda d: d[2] * d[3])
                out = ((d[0] + d[2] / 2) / w, (d[1] + d[3] / 2) / h)
                self.last_face_t = time.time()
        self._ff_t, self._ff_last = t, (None if out is None else (*out, time.time() - t))
        return None if out is None else (*out, time.time() - t)

    # --- faces -------------------------------------------------------------------
    def _brighten(self, f: np.ndarray) -> np.ndarray:
        """Lift dark frames (the robot camera under-exposes indoors) so faces can be found."""
        mean = sum(cv2.mean(f)[:3]) / 3            # same as f.mean(), without a float copy
        if mean >= 90:
            return f
        gamma = round(max(0.35, np.log(110 / 255) / np.log(max(mean, 1) / 255)), 2)
        lut = self._luts.get(gamma)
        if lut is None:
            lut = self._luts[gamma] = (np.linspace(0, 1, 256) ** gamma * 255).astype(np.uint8)
        f = cv2.LUT(f, lut)
        lab = cv2.cvtColor(f, cv2.COLOR_BGR2LAB)
        lab[..., 0] = self._clahe.apply(lab[..., 0])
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
        f = self._fresh_frame()
        if f is None:
            return []
        people = []
        faces = self._faces(f)
        vfaces = []
        if faces and self._vision is not None:
            try:
                vfaces, _ = self._vision.find(self._brighten(f), bodies=False)
            except Exception as e:
                print(f"[faces] Vision: {e}")
        for d, emb in faces:
            name, score = self._match(emb)
            yaw = _vision_yaw(d, vfaces)
            turned = abs(yaw) > TURNED_DEG if yaw is not None else abs(turn_of(d)) > TURNED
            small = d[2] * WORK_WIDTH / f.shape[1] < MIN_FACE_PX
            people.append({"name": name, "score": round(score, 2),
                           "size": float(d[2] / f.shape[1]), "x": float((d[0] + d[2] / 2) / f.shape[1]),
                           "unsure": name is None and (turned or small),
                           "why": "turned away" if turned else "too far away" if small else "",
                           "box": (float(d[0]) / f.shape[1], float(d[1]) / f.shape[0],
                                   float(d[2]) / f.shape[1], float(d[3]) / f.shape[0])})
        self.look_overlay = {"t": time.time(), "people": people}   # for the diagnostics app
        return people

    # --- learning faces ----------------------------------------------------------
    def enroll(self, name: str, seconds: float = 5.0) -> int:
        """Collect embeddings of the one face in view for a few seconds; return how many."""
        got: list[np.ndarray] = []
        self._fresh_frame()                       # make sure the camera is streaming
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
            self.known[name] = (self.known.get(name, []) + got)[-120:]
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


def _vision_yaw(d: np.ndarray, vfaces: list[dict]) -> float | None:
    """Head angle Vision measured for the YuNet face d (matched by centre), if any."""
    cx, cy = d[0] + d[2] / 2, d[1] + d[3] / 2
    best = None
    for v in vfaces:
        dist = np.hypot(v["x"] + v["w"] / 2 - cx, v["y"] + v["h"] / 2 - cy)
        if dist < max(d[2], v["w"]) and (best is None or dist < best[0]) and v.get("yaw") is not None:
            best = (dist, v["yaw"])
    return None if best is None else best[1]


def turn_of(d: np.ndarray) -> float:
    """How far a detected face is turned left/right: nose offset from the eyes' midpoint, in
    eye-distances (0 = facing the camera, about +-0.5 = side-on). YuNet row: box, then right eye,
    left eye, nose tip, mouth corners."""
    rx, lx, nx = float(d[4]), float(d[6]), float(d[8])
    eye = abs(lx - rx)
    return (nx - (rx + lx) / 2) / max(eye, 1.0) if eye > 2 else 1.0


def describe(people: list[dict]) -> str:
    """One line for the brain about who the camera sees."""
    if not people:
        return "[Camera: no face visible right now, so you can't tell who is speaking.]"
    main = people[0]
    if main.get("unsure"):
        return (f"[Camera: there's a face, but it's {main['why']}, so you can't tell who it is yet. "
                "That is not a stranger, just not a good look.]")
    who = main["name"] or "someone you don't recognise"
    others = [p["name"] or "an unrecognised person" for p in people[1:]]
    extra = f" Also in view: {', '.join(others)}." if others else ""
    note = "" if main["name"] else f" Don't assume they are {config.OWNER}."
    return f"[Camera: the person in front of you is {who}.{extra}{note}]"
