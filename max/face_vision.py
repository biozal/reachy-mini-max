"""Faces and people with Apple's Vision framework (built into macOS, runs on the Neural Engine).

Used for following people: it finds faces a little more often than YuNet in a dim room, reports
which way each face is turned (yaw), and can also find upper bodies, so Max keeps tracking you when
your face is turned away or too dark to see. It can't tell *who* someone is: recognition stays with
SFace (faces.py), which also keeps the face prints people already enrolled valid.

macOS only (needs pyobjc-framework-Vision); faces.py falls back to YuNet anywhere else.
"""
from __future__ import annotations

import cv2
import numpy as np


class VisionFinder:
    def __init__(self) -> None:
        import Quartz
        import Vision
        self._Q, self._V = Quartz, Vision
        self._space = Quartz.CGColorSpaceCreateDeviceRGB()
        self.find(np.zeros((64, 64, 3), np.uint8))        # load the models now, not on first use

    def _cgimage(self, bgr: np.ndarray):
        Q = self._Q
        bgra = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA)
        h, w = bgra.shape[:2]
        prov = Q.CGDataProviderCreateWithData(None, bgra.tobytes(), bgra.nbytes, None)
        return Q.CGImageCreate(w, h, 8, 32, w * 4, self._space,
                               Q.kCGBitmapByteOrder32Little | Q.kCGImageAlphaNoneSkipFirst,
                               prov, None, False, Q.kCGRenderingIntentDefault)

    def find(self, bgr: np.ndarray, bodies: bool = True) -> tuple[list[dict], list[dict]]:
        """(faces, upper bodies), biggest first. Each: x, y, w, h in pixels (top-left origin);
        faces also have 'yaw' in degrees (0 = facing the camera, + / - = turned) or None."""
        V = self._V
        h, w = bgr.shape[:2]
        handler = V.VNImageRequestHandler.alloc().initWithCGImage_options_(self._cgimage(bgr), None)
        fr = V.VNDetectFaceRectanglesRequest.alloc().init()
        reqs = [fr]
        if bodies:
            br = V.VNDetectHumanRectanglesRequest.alloc().init()
            br.setUpperBodyOnly_(True)
            reqs.append(br)
        handler.performRequests_error_(reqs, None)

        def box(o) -> dict:
            b = o.boundingBox()                      # normalised, origin bottom-left
            return {"x": b.origin.x * w, "y": (1 - b.origin.y - b.size.height) * h,
                    "w": b.size.width * w, "h": b.size.height * h}
        faces = []
        for o in fr.results() or []:
            d = box(o)
            yaw = o.yaw()
            d["yaw"] = None if yaw is None else float(yaw) * 57.2958
            faces.append(d)
        people = [box(o) for o in (br.results() or [])] if bodies else []
        key = lambda d: d["w"] * d["h"]  # noqa: E731
        return sorted(faces, key=key, reverse=True), sorted(people, key=key, reverse=True)
