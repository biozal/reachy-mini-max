"""Play Max's voice presets (and his thinking beeps) on the robot's own speaker.

Usage:
    python voice_preview.py                   # every preset
    python voice_preview.py cutie cutie_room  # just some
    python voice_preview.py beeps             # the thinking bee-boops

Plays straight to the "Reachy Mini Audio" device, so it works while Max is running. The samples
never say "Max", so a running Max won't think he's being called. Pick one with VOICE_PRESET in
max/config.py.
"""
import sys
import time

import gi
import numpy as np

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

from max import config  # noqa: E402
from max.body import droid_chatter  # noqa: E402
from max.voice import PRESETS, Voice  # noqa: E402
from reachy_mini.media.device_detection import get_audio_device  # noqa: E402

SR = 16000


def main() -> None:
    Gst.init(None)
    sink = get_audio_device("Sink") or ""
    if "Reachy Mini Audio" not in sink:
        sys.exit("Robot speaker not found (is the USB cable plugged in?). Not playing on the Mac.")
    pipe = Gst.parse_launch(
        "appsrc name=src format=time is-live=true "
        f"caps=audio/x-raw,format=F32LE,rate={SR},channels=1,layout=interleaved "
        f'! audioconvert ! audioresample ! osxaudiosink unique-id="{sink}"')
    src = pipe.get_by_name("src")
    pipe.set_state(Gst.State.PLAYING)

    def play(audio: np.ndarray, gap: float = 0.8) -> None:
        audio = np.asarray(audio, dtype=np.float32)
        src.emit("push-buffer", Gst.Buffer.new_wrapped(audio.tobytes()))
        time.sleep(len(audio) / SR + gap)

    for i, name in enumerate(sys.argv[1:] or list(PRESETS), 1):
        if name == "beeps":
            print("▶ thinking beeps")
            for _ in range(4):
                play(droid_chatter(SR) * config.THINKING_SOUNDS_VOLUME, gap=1.2)
            continue
        print(f"▶ {i}. {name}  ({PRESETS[name].voice})")
        play(Voice(name, out_sr=SR).synthesize(f"Hi there! This is voice number {i}, {name}. Do you like how I sound?"))
    pipe.set_state(Gst.State.NULL)


if __name__ == "__main__":
    main()
