"""Diagnostics for the MaxMonitor app (apps/MaxMonitor): a small HTTP server on this Mac only.

    GET  /status                 state, nap, mic, who he sees and hears, timings, CPU, memory
    GET  /frame.jpg[?enhanced=1] the latest camera frame with what Max detected drawn on it
                                 (enhanced = brightened the way his face finders see it;
                                 204 while the camera is off or has no frame)
    GET  /log?since=N            log lines after sequence number N (everything Max prints)
    GET  /memory/facts?q=…       facts (all, or the closest to q); &limit=
    GET  /memory/conversations?days=1
    POST /nap?minutes=N          nap: mic muted, camera off      POST /wake   end a nap early

Bound to 127.0.0.1 only, and every request needs the token in ~/.max_diag_token (created with
owner-only permissions), so other users and other machines can't see the camera or memory.
Nothing here can turn the mic or camera ON outside a nap: the app only watches, naps and wakes.
"""
from __future__ import annotations

import io
import json
import os
import secrets
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config

TOKEN_FILE = Path.home() / ".max_diag_token"
LOG_KEEP = 5000


# --- log capture -------------------------------------------------------------------------
class LogBuffer(io.TextIOBase):
    """Tee for sys.stdout/sys.stderr: writes through and keeps the last LOG_KEEP lines."""
    lines: deque = deque(maxlen=LOG_KEEP)
    seq = 0
    _lock = threading.Lock()
    _partial: dict[int, str] = {}

    def __init__(self, stream, stream_id: int):
        self.stream, self.stream_id = stream, stream_id

    def write(self, s: str) -> int:
        n = self.stream.write(s)
        with LogBuffer._lock:
            text = LogBuffer._partial.get(self.stream_id, "") + s
            *done, rest = text.split("\n")
            LogBuffer._partial[self.stream_id] = rest
            for line in done:
                if line.strip():
                    LogBuffer.seq += 1
                    LogBuffer.lines.append((LogBuffer.seq, time.time(), line))
        return n

    def flush(self) -> None:
        self.stream.flush()

    def isatty(self) -> bool:
        return False

    @property
    def encoding(self):
        return getattr(self.stream, "encoding", "utf-8")

    @classmethod
    def install(cls) -> None:
        if not isinstance(sys.stdout, LogBuffer):
            sys.stdout = cls(sys.stdout, 1)
            sys.stderr = cls(sys.stderr, 2)

    @classmethod
    def since(cls, seq: int, limit: int = 1000) -> list[dict]:
        with cls._lock:
            out = [{"seq": s, "t": t, "line": l} for s, t, l in cls.lines if s > seq]
        return out[-limit:]


# --- token -------------------------------------------------------------------------------
def token() -> str:
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    t = secrets.token_urlsafe(24)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(t)
    return t


# --- views -------------------------------------------------------------------------------
def _status(bot) -> dict:
    b, e = bot.body, bot.eyes
    now = time.time()
    cam = "none"
    if e is not None:
        cam = "off" if getattr(e, "_off", False) else ("resting" if not e.camera_awake else "on")
    h = getattr(bot, "diag_health", {}) or {}
    return {
        "time": now,
        "state": bot.state, "state_for": round(now - bot.state_t, 1),
        "napping": bool(b.mic_off), "nap_until": getattr(bot, "nap_until", None),
        "asleep": bot.asleep, "awake_until": bot.awake_until,
        "camera": cam,
        "frame_age": round(now - e._frame_t, 2) if e is not None and getattr(e, "_frame_t", 0) else None,
        "face_seen_ago": round(time.monotonic() - b._face_seen, 1) if b._face_seen else None,
        "head_yaw": round(b._yaw, 1), "head_pitch": round(b._pitch, 1),
        "voice_direction": None if not b.doa else round(90 - b.doa[0] * 57.2958, 0),
        "voice_active": bool(b.doa and b.doa[1]),
        "sees": getattr(bot, "diag_sees", None),
        "heard": getattr(bot, "diag_voice", None),
        "timing": getattr(bot, "diag_timing", None),
        "health": h,
        "known_faces": sorted(e.known) if e is not None else [],
        "known_voices": sorted(bot.voices.known) if bot.voices is not None else [],
        "model": config.LLM_MODEL,
        "log_seq": LogBuffer.seq,
    }


def _frame_jpeg(bot, enhanced: bool = False) -> bytes | None:
    import cv2
    e = bot.eyes
    if e is None or getattr(e, "_off", False):
        return None
    f = e.frame()
    if f is None:
        return None
    if enhanced:                     # the brightened image Max's face finders actually look at
        f = e._brighten(f)
    h, w = f.shape[:2]
    now = time.time()
    tr = getattr(e, "track_overlay", None)
    if tr and now - tr["t"] < 1.5:
        for x, y, bw, bh in tr.get("bodies", []):
            cv2.rectangle(f, (int(x * w), int(y * h)), (int((x + bw) * w), int((y + bh) * h)), (255, 160, 0), 2)
        for x, y, bw, bh, yaw in tr.get("faces", []):
            cv2.rectangle(f, (int(x * w), int(y * h)), (int((x + bw) * w), int((y + bh) * h)), (0, 220, 0), 2)
            if yaw is not None:
                cv2.putText(f, f"yaw {yaw:+.0f}", (int(x * w), int((y + bh) * h) + 18),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 0), 1, cv2.LINE_AA)
    lo = getattr(e, "look_overlay", None)
    if lo and now - lo["t"] < 8:
        for p in lo["people"]:
            x, y, bw, bh = p["box"]
            label = p["name"] or (f"? ({p['why']})" if p.get("unsure") else "unknown")
            label += f" {p['score']:.2f}"
            color = (0, 200, 255) if p["name"] else (0, 140, 255) if p.get("unsure") else (0, 0, 255)
            cv2.rectangle(f, (int(x * w), int(y * h)), (int((x + bw) * w), int((y + bh) * h)), color, 2)
            cv2.putText(f, label, (int(x * w), max(14, int(y * h) - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)
    ok, jpg = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return jpg.tobytes() if ok else None


def _facts(q: str, limit: int) -> list[dict]:
    from .memory import get_memory
    mem = get_memory()
    if q:
        hits = mem.search(q, k=limit, min_sim=0.3, include_pinned=True)
        ids = [h["id"] for h in hits]
        sims = {h["id"]: round(h["sim"], 2) for h in hits}
    else:
        ids, sims = None, {}
    with mem._lock:
        if ids is None:
            rows = mem.db.execute("SELECT id, text, about, source, pinned, updated FROM facts "
                                  "ORDER BY pinned DESC, updated DESC LIMIT ?", (limit,)).fetchall()
        elif ids:
            marks = ",".join("?" * len(ids))
            rows = mem.db.execute(f"SELECT id, text, about, source, pinned, updated FROM facts WHERE id IN ({marks})",
                                  ids).fetchall()
            rows.sort(key=lambda r: ids.index(r[0]))
        else:
            rows = []
    return [{"id": r[0], "text": r[1], "about": r[2], "source": r[3], "pinned": bool(r[4]),
             "updated": r[5], "sim": sims.get(r[0])} for r in rows]


def _conversations(days: float) -> list[dict]:
    from .memory import get_memory
    mem = get_memory()
    with mem._lock:
        rows = mem.db.execute("SELECT ts, speaker, said, reply FROM conversations WHERE ts >= ? ORDER BY ts DESC",
                              (time.time() - days * 86400,)).fetchall()
    return [{"t": r[0], "speaker": r[1], "said": r[2], "reply": r[3]} for r in rows]


# --- server ------------------------------------------------------------------------------
def serve(bot, port: int) -> None:
    secret = token()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # keep Max's log clean
            pass

        def _send(self, code: int, body: bytes = b"", kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _json(self, obj) -> None:
            self._send(200, json.dumps(obj).encode())

        def _authorized(self) -> bool:
            if secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {secret}"):
                return True
            self._send(401, b'{"error": "token"}')
            return False

        def do_GET(self):
            if not self._authorized():
                return
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/status":
                    self._json(_status(bot))
                elif u.path == "/frame.jpg":
                    jpg = _frame_jpeg(bot, q.get("enhanced") == "1")
                    self._send(200, jpg, "image/jpeg") if jpg else self._send(204)
                elif u.path == "/log":
                    self._json(LogBuffer.since(int(q.get("since", 0))))
                elif u.path == "/memory/facts":
                    self._json(_facts(q.get("q", "").strip(), min(500, int(q.get("limit", 200)))))
                elif u.path == "/memory/conversations":
                    self._json(_conversations(min(90.0, float(q.get("days", 1)))))
                else:
                    self._send(404)
            except Exception as ex:
                self._send(500, json.dumps({"error": str(ex)}).encode())

        def do_POST(self):
            if not self._authorized():
                return
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/nap":
                minutes = max(0.2, min(720.0, float(q.get("minutes", 10))))
                bot._nap_request = minutes * 60
                print(f"   📱 MaxMonitor: nap for {minutes:g} min", flush=True)
                self._json({"ok": True})
            elif u.path == "/wake":
                bot._wake_now = True
                print("   📱 MaxMonitor: wake up", flush=True)
                self._json({"ok": True})
            else:
                self._send(404)

    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        print(f"[diag] couldn't start the diagnostics server on port {port}: {e}", flush=True)
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"✓ Diagnostics for MaxMonitor on http://127.0.0.1:{port} (token in {TOKEN_FILE})", flush=True)
