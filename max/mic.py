"""Hardware mic mute for naps: the ReSpeaker array's own gain (AUDIO_MGR_MIC_GAIN) set to 0.

Why not stop the audio pipeline: the SDK runs ONE GStreamer pipeline for mic and speaker
(echo cancellation needs both on one clock). Stopping and restarting it left Max deaf (the
echo canceller zeroed the mic) and leaking ~10 MB/s. Muting in the mic's DSP leaves the
pipeline alone: the speaker keeps working and nothing needs restarting.

The gain is saved to data/mic_gain.json before muting, and ensure_unmuted() at startup puts it
back if Max ever stopped mid-nap, so a crash can't leave him permanently deaf.
"""
from __future__ import annotations

import json

from . import config

PARAM = "AUDIO_MGR_MIC_GAIN"
GAIN_FILE = config.ROOT / "data" / "mic_gain.json"
DEFAULT_GAIN = 90.0          # the robot's factory value


def _device():
    from reachy_mini.media.audio_control_utils import init_respeaker_usb
    return init_respeaker_usb()


def _saved_gain() -> float:
    try:
        g = float(json.loads(GAIN_FILE.read_text())["gain"])
        return g if g > 0 else DEFAULT_GAIN
    except Exception:
        return DEFAULT_GAIN


def gain() -> float | None:
    r = _device()
    if r is None:
        return None
    try:
        return float(r.read(PARAM)[0])
    finally:
        r.close()


def mute() -> bool:
    """Mute the mic in hardware. True if it's now at 0."""
    r = _device()
    if r is None:
        return False
    try:
        g = float(r.read(PARAM)[0])
        if g > 0:
            GAIN_FILE.parent.mkdir(parents=True, exist_ok=True)
            GAIN_FILE.write_text(json.dumps({"gain": g}))
        r.write(PARAM, [0.0])
        return float(r.read(PARAM)[0]) == 0.0
    finally:
        r.close()


def unmute() -> bool:
    """Restore the saved gain. True if the mic is live again."""
    r = _device()
    if r is None:
        return False
    try:
        r.write(PARAM, [_saved_gain()])
        return float(r.read(PARAM)[0]) > 0
    finally:
        r.close()


def ensure_unmuted() -> None:
    """At startup: if the mic was left muted (Max stopped mid-nap), unmute it."""
    try:
        if gain() == 0.0:
            print("   [mic] was left muted (stopped during a nap?); unmuting", flush=True)
            unmute()
    except Exception as e:
        print(f"   [mic] couldn't check the mic gain: {e}", flush=True)
