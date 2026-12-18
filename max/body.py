"""Max's body language: follows your face, antennas, head tilts, turning toward a voice, chirps.

One motion thread owns the head and antennas and streams smooth targets to the robot (~30 Hz).
Everything else only changes what it aims for:
  - the face tracker sets where to look (yaw/pitch),
  - gestures (thinking tilt, antenna wiggle) are offsets on top, so they never fight tracking,
  - sleep/wake pause the stream and use the SDK's own moves.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque

import numpy as np

from reachy_mini.utils import create_head_pose

from . import config

# Reachy Mini Lite camera at 1920x1080 (the SDK's calibration for that mode).
CAM_W, CAM_H, CAM_F = 1920, 1080, 821.0
YAW_LIMIT, PITCH_UP, PITCH_DOWN = 45.0, -20.0, 25.0   # degrees; + yaw = left, + pitch = down
TRACK_GAIN = 0.6        # fraction of the error corrected per camera look (avoids overshoot)
DEADBAND = 2.5          # degrees: ignore tiny offsets so Max doesn't jitter
LOST_AFTER = 3.0        # seconds without a face before easing back to centre
CAMERA_LAG = 0.12       # seconds between a frame being taken and us seeing it
IDLE_AFTER = 10         # seconds without a face before tracking slows to TRACK_IDLE_HZ
ANTENNAS = ["right_antenna", "left_antenna"]
ANTENNA_REST_AFTER = 1.5  # seconds settled at rest before the antenna motors are switched off
CAMERA_REST_AFTER = 60  # seconds without a face or speech before the camera stream stops
FACE_PRIORITY = 1.5     # seconds: a face seen this recently beats the voice direction
VOICE_HOLD = 8.0        # seconds to keep looking toward a voice after it stops
VOICE_MOVE_MIN = 8.0    # degrees: smaller changes in voice direction are ignored (DoA is noisy)


def chirp(kind: str = "wake", sr: int = 16000) -> np.ndarray:
    """Tiny R2-style blips so you know Max heard you (played on the robot's speaker)."""
    notes = {"wake": [(880, 0.07), (1320, 0.09)], "sleep": [(990, 0.08), (660, 0.12)]}[kind]
    out = []
    for f, d in notes:
        t = np.arange(int(sr * d)) / sr
        env = np.minimum(1, np.minimum(t, d - t) * 60)
        out.append(0.35 * env * np.sin(2 * np.pi * f * t * (1 + 0.15 * t / d)))
    return np.concatenate(out).astype(np.float32)


def droid_chatter(sr: int = 16000, rng: np.random.Generator | None = None) -> np.ndarray:
    """A burst of original droid-style 'bee-boop' whistles, different every time.

    2-5 short notes; each is a pure tone with a pitch slide (up, down or a quick warble),
    soft attack/release, and a little 2nd harmonic so it sounds like a tiny speaker.
    """
    rng = rng or np.random.default_rng()
    out = []
    for _ in range(int(rng.integers(2, 6))):
        d = float(rng.uniform(0.05, 0.16))
        t = np.arange(int(sr * d)) / sr
        f0 = float(rng.uniform(400, 1100))
        kind = rng.choice(["up", "down", "warble", "flat"], p=[0.3, 0.3, 0.25, 0.15])
        if kind == "up":
            f = f0 * (1 + 0.6 * t / d)
        elif kind == "down":
            f = f0 * (1.5 - 0.6 * t / d)
        elif kind == "warble":
            f = f0 * (1 + 0.12 * np.sin(2 * np.pi * float(rng.uniform(18, 30)) * t))
        else:
            f = np.full_like(t, f0)
        phase = 2 * np.pi * np.cumsum(f) / sr
        env = np.minimum(1, np.minimum(t, d - t) * 80)
        out.append(0.22 * env * (np.sin(phase) + 0.25 * np.sin(2 * phase)))
        out.append(np.zeros(int(sr * float(rng.uniform(0.02, 0.07)))))
    return np.concatenate(out).astype(np.float32)


def _approach(cur: float, target: float, dt: float, tau: float, max_speed: float) -> float:
    """Smoothly move cur toward target: first-order lag, capped speed."""
    step = (target - cur) * min(1.0, dt / tau)
    cap = max_speed * dt
    return cur + max(-cap, min(cap, step))


class Body:
    """Owns the robot's head and antennas: smooth motion stream, face/voice following and gestures."""
    def __init__(self, mini, eyes=None):
        self.mini = mini
        self.eyes = eyes if getattr(config, "FOLLOW_FACES", True) else None
        self._lock = threading.Lock()
        # Where to look (tracking) and gesture offsets on top, all in degrees / radians for antennas.
        self.look_yaw = self.look_pitch = 0.0
        self.g_roll = self.g_pitch = 0.0
        self.antennas = [0.0, 0.0]
        # What we last sent (smoothed).
        self._yaw = self._pitch = self._roll = 0.0
        self._ant = [0.0, 0.0]
        self._history: deque = deque(maxlen=60)     # (time, yaw, pitch) actually commanded
        self._paused = True
        self._face_seen = 0.0
        self._speech_heard = time.monotonic()  # last time someone (not Max) was heard speaking
        self._voice_hold = 0.0
        self._wiggle_id = 0
        # Antenna servos "hunt" (buzz +-4 encoder steps ~35x a second) when holding still, so
        # they're switched off while resting and back on whenever they need to move.
        self._ant_on = True
        self._ant_still_since: float | None = None
        self.tracking = self.eyes is not None
        # Voice direction (mic array), polled by one thread: the only reader of the USB DoA.
        self.doa = None                      # latest (angle_rad, speech_detected) or None
        self.mic_off = False                 # during a nap: no direction-of-arrival polling
        self.speaking_until = 0.0            # time.time() until which Max himself is talking
        self.engaged = lambda: False         # set by main: True while in a conversation
        self._get_doa = None
        self._voice_angles: deque = deque(maxlen=6)
        self._doa_log: deque = deque(maxlen=300)   # (time.time(), angle, speech) ~30 s

        # Start centred with the body facing forward, then hand the head to the stream.
        try:
            mini.goto_target(head=create_head_pose(), antennas=[0, 0], body_yaw=0.0, duration=0.8)
        except Exception as e:
            print(f"[body] {e}")
        self._paused = False
        threading.Thread(target=self._motion_loop, daemon=True).start()
        if self.eyes is not None:
            threading.Thread(target=self._track_loop, daemon=True).start()

    def start_voice_tracking(self, get_doa, engaged) -> None:
        """Follow the voice of whoever is talking to Max when his camera can't see them."""
        self._get_doa, self.engaged = get_doa, engaged
        threading.Thread(target=self._voice_loop, daemon=True).start()

    def _voice_loop(self) -> None:
        """Poll the mic array's direction of arrival (~10 Hz) and look toward a voice when no face is seen."""
        while True:
            time.sleep(0.1)
            if self.mic_off:                 # napping: don't even read the mic array
                self.doa = None
                continue
            try:
                self.doa = self._get_doa()
                if self.doa is not None:
                    self._doa_log.append((time.time(), self.doa[0], self.doa[1]))
                    if self.doa[1] and time.time() > self.speaking_until + 0.4:   # someone (not Max) talking
                        self._speech_heard = time.monotonic()
                        if self.eyes is not None and hasattr(self.eyes, "wake_camera") and not self.eyes.camera_awake:
                            self.eyes.wake_camera()
            except Exception as e:
                print(f"[voice tracking] {e}")
                time.sleep(2)
                continue
            if (self.doa is None or not self.doa[1] or self._paused
                    or not getattr(config, "FOLLOW_VOICE", True)
                    or time.time() < self.speaking_until + 0.4    # that's Max's own voice
                    or not self.engaged()):
                continue
            self._voice_angles.append(self.doa[0])
            if len(self._voice_angles) < 3:
                continue
            now = time.monotonic()
            if now - self._face_seen < FACE_PRIORITY:
                continue                      # we can see them: the face tracker is in charge
            yaw = math.degrees(math.pi / 2 - float(np.median(self._voice_angles)))
            yaw = max(-YAW_LIMIT, min(YAW_LIMIT, yaw))
            self._voice_hold = now + VOICE_HOLD
            if abs(yaw - self.look_yaw) >= VOICE_MOVE_MIN:
                self.look_yaw, self.look_pitch = yaw, 0.0

    # --- the two loops -------------------------------------------------------------
    def _motion_loop(self) -> None:
        """Stream smoothed head/antenna targets to the robot ~30 times a second."""
        last = time.monotonic()
        while True:
            time.sleep(1 / 30)
            now = time.monotonic()
            dt, last = now - last, now
            if self._paused:
                continue
            self._yaw = _approach(self._yaw, self.look_yaw, dt, 0.18, 160)
            self._pitch = _approach(self._pitch, self.look_pitch + self.g_pitch, dt, 0.18, 120)
            self._roll = _approach(self._roll, self.g_roll, dt, 0.15, 120)
            self._ant = [_approach(c, t, dt, 0.06, 12) for c, t in zip(self._ant, self.antennas)]
            if getattr(config, "ANTENNA_REST", True):
                resting = all(abs(v) < 0.01 for v in (*self.antennas, *self._ant))
                if not resting:
                    self._ant_still_since = None
                    self._antenna_power(True)
                elif self._ant_still_since is None:
                    self._ant_still_since = now
                elif now - self._ant_still_since > ANTENNA_REST_AFTER:
                    self._antenna_power(False)
            self._history.append((now, self._yaw, self._pitch - self.g_pitch))
            try:
                self.mini.set_target(head=create_head_pose(roll=self._roll, pitch=self._pitch,
                                                           yaw=self._yaw, degrees=True),
                                     antennas=list(self._ant))
            except Exception as e:  # motion is cosmetic; never crash the chat
                print(f"[body] {e}")
                time.sleep(1)

    def _antenna_power(self, on: bool) -> None:
        """Switch the antenna motors on or off (only when that changes)."""
        if on == self._ant_on:
            return
        try:
            (self.mini.enable_motors if on else self.mini.disable_motors)(ids=ANTENNAS)
            self._ant_on = on
        except Exception as e:
            print(f"[body] antennas {'on' if on else 'off'}: {e}")

    def _pose_at(self, t: float) -> tuple[float, float]:
        """Head yaw/pitch (degrees, without gesture tilt) at monotonic time t."""
        best = (self._yaw, self._pitch - self.g_pitch)
        for ht, y, p in reversed(self._history):
            best = (y, p)
            if ht <= t:
                break
        return best

    def _track_loop(self) -> None:
        """Find the biggest face ~10 times a second and aim the head at it; drift back to centre if lost.

        When nobody has been seen for IDLE_AFTER seconds it only checks TRACK_IDLE_HZ times a
        second (a face walking up is still noticed within a fraction of a second)."""
        idle_period = 1 / max(0.5, getattr(config, "TRACK_IDLE_HZ", 3))
        while True:
            now = time.monotonic()
            idle = now - self._face_seen > IDLE_AFTER
            time.sleep(idle_period if idle else 0.1)
            if self.eyes is not None and hasattr(self.eyes, "sleep_camera"):
                quiet = now - max(self._face_seen, self._speech_heard) > CAMERA_REST_AFTER
                if quiet and self.eyes.camera_awake:
                    self.eyes.sleep_camera()
                if not self.eyes.camera_awake:
                    continue                  # resting: speech (voice loop) wakes it
            if self._paused or not self.tracking:
                continue
            try:
                face = self.eyes.find_face()
            except Exception as e:
                print(f"[tracking] {e}")
                time.sleep(2)
                continue
            now = time.monotonic()
            if face is None:
                if now - self._face_seen > LOST_AFTER and now > self._voice_hold:
                    self.look_yaw *= 0.9      # ease back to centre
                    self.look_pitch *= 0.9
                continue
            x, y, age = face
            self._face_seen = now
            # Angle of the face from the camera's centre at the moment the frame was taken.
            ax = math.degrees(math.atan((x * CAM_W - CAM_W / 2) / CAM_F))
            ay = math.degrees(math.atan((y * CAM_H - CAM_H / 2) / CAM_F))
            yaw0, pitch0 = self._pose_at(now - age - CAMERA_LAG)
            if abs(ax) > DEADBAND:
                self.look_yaw = max(-YAW_LIMIT, min(YAW_LIMIT, yaw0 - TRACK_GAIN * ax))
            if abs(ay) > DEADBAND:
                self.look_pitch = max(PITCH_UP, min(PITCH_DOWN, pitch0 + TRACK_GAIN * ay))

    # --- gestures (same calls main.py always used) -----------------------------
    def neutral(self) -> None:
        """Clear gesture offsets: head level, antennas down (tracking keeps going)."""
        self.g_roll = self.g_pitch = 0.0
        self.antennas = [0.0, 0.0]

    def alert(self) -> None:
        """Antenna wiggle: 'I heard my name!'"""
        self._wiggle_id += 1
        me = self._wiggle_id

        def run():
            for a in ([0.5, -0.5], [-0.5, 0.5], [0.0, 0.0]):
                if self._wiggle_id != me:
                    return
                self.antennas = a
                time.sleep(0.15)
        threading.Thread(target=run, daemon=True).start()

    def thinking(self) -> None:
        """Curious head tilt with raised antennas while Max thinks."""
        self.g_roll, self.g_pitch = 12.0, -8.0
        self.antennas = [0.7, 0.2]

    def voice_angle(self, t0: float, t1: float) -> float | None:
        """Median direction of sound between two time.time() moments (e.g. while you spoke).

        Readings flagged as speech by the mic array are preferred; its flag lags, so fall
        back to every reading in the window.
        """
        window = [(a, sp) for t, a, sp in list(self._doa_log) if t0 - 0.2 <= t <= t1]
        speech = [a for a, sp in window if sp]
        pick = speech if len(speech) >= 2 else [a for a, _ in window]
        return float(np.median(pick)) if pick else None

    def hold_gaze(self, seconds: float) -> None:
        """Keep looking where we're looking (no drifting back to centre) for a while; 0 releases."""
        self._voice_hold = time.monotonic() + seconds if seconds > 0 else 0.0

    def turn_toward(self, doa_angle: float) -> None:
        """Look toward a voice (DoA: 0 rad = left, pi/2 = front, pi = right), unless a face is in view."""
        if time.monotonic() - self._face_seen < 1.0:
            return  # already looking at someone; the tracker handles it
        yaw = math.degrees(math.pi / 2 - doa_angle)
        if abs(yaw) < 8:
            return
        self.look_yaw = max(-YAW_LIMIT, min(YAW_LIMIT, yaw))
        self.look_pitch = 0.0
        self._voice_hold = time.monotonic() + VOICE_HOLD   # give the camera time to find the face

    def sleep(self) -> None:
        """Pause the motion stream and play the SDK's go-to-sleep move."""
        self._paused = True
        self._run_move(self.mini.goto_sleep)

    def wake(self) -> None:
        """Play the SDK's wake-up move, then resume the motion stream from neutral."""
        def move():
            self.mini.wake_up()
            self._yaw = self._pitch = self._roll = self.look_yaw = self.look_pitch = 0.0
            self.neutral()
            self._ant = [0.0, 0.0]
            self._paused = False
        self._run_move(move)

    def _run_move(self, fn) -> None:
        """Run a blocking SDK move in the background, one at a time."""
        def run():
            with self._lock:
                try:
                    self._antenna_power(True)       # sleep/wake moves the antennas too
                    self._ant_still_since = None
                    fn()
                except Exception as e:
                    print(f"[body] {e}")
        threading.Thread(target=run, daemon=True).start()
