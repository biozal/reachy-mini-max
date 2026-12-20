"""Mic watchdog: a stalled mic makes Max exit for a fresh start instead of
restarting the audio pipeline in-process (which left him deaf or dead)."""
import time

import pytest

from max.ears import SR, Ears, MicStalled


class Media:
    def __init__(self):
        self.calls = []

    def stop_recording(self):
        self.calls.append("stop")

    def start_recording(self):
        self.calls.append("start")


def _ears():
    e = Ears.__new__(Ears)          # skip loading VAD and Whisper
    e.media = Media()
    return e


def _window(e, samples, peak=0.1, seconds=3.5):
    e._watch_t = time.monotonic() - seconds
    e._watch_n = samples
    e._peak = peak
    e._watchdog()


def test_healthy_mic_is_left_alone():
    e = _ears()
    for _ in range(5):
        _window(e, int(SR * 3.5))
    assert e.media.calls == []


def test_one_slow_window_is_forgiven():
    e = _ears()
    _window(e, int(SR * 1.0))        # brief hiccup
    _window(e, int(SR * 3.5))        # back to normal
    _window(e, int(SR * 1.0))
    assert e.media.calls == []


def test_two_slow_windows_exit_without_touching_the_pipeline():
    e = _ears()
    _window(e, int(SR * 1.0))
    with pytest.raises(MicStalled):
        _window(e, int(SR * 1.0))
    assert e.media.calls == []       # never stop/start the robot's audio in-process


def test_pure_silence_exits():
    e = _ears()
    with pytest.raises(MicStalled):
        for _ in range(4):
            _window(e, int(SR * 3.5), peak=0.0)


def test_not_swallowed_by_except_exception():
    assert not issubclass(MicStalled, Exception)
