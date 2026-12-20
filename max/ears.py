"""Max's ears: robot mic -> voice activity detection -> Whisper transcription."""
from __future__ import annotations

import time
from typing import Callable, Optional

import numpy as np
import torch

from . import config

SR = 16000
FRAME = 512  # samples per Silero VAD frame at 16 kHz (32 ms)


class MicStalled(BaseException):
    """The mic stopped delivering audio. Max exits (code 75) and run_max.sh starts him fresh.

    Restarting the audio pipeline inside the running process (stop_recording/start_recording)
    left Max deaf, leaking memory, or, on 2026-12-18 after a macOS audio reset, dead. A new
    process sets up the robot's audio from scratch. A BaseException, like KeyboardInterrupt, so
    no `except Exception` along the way can swallow it.
    """
    EXIT_CODE = 75


class Ears:
    """Max's hearing: pulls robot-mic audio, finds speech with Silero VAD, transcribes with Whisper."""
    def __init__(self, media):
        from silero_vad import load_silero_vad
        import mlx_whisper

        self.media = media
        self.vad = load_silero_vad()
        self.whisper = mlx_whisper
        if media.get_input_audio_samplerate() != SR:
            raise RuntimeError(f"Expected 16 kHz mic, got {media.get_input_audio_samplerate()}")
        # Warm up Whisper so the first reply isn't slow.
        self.transcribe(np.zeros(SR, dtype=np.float32))

    def flush(self) -> None:
        """Throw away anything buffered (e.g. Max hearing himself talk)."""
        # The mic streams forever, so "empty" never happens: drain until a pull has to
        # wait for live audio (i.e. the backlog is gone), with a hard cap.
        for _ in range(400):
            t = time.monotonic()
            if self.media.get_audio_sample() is None or time.monotonic() - t > 0.004:
                break
        self._buf = np.zeros(0, dtype=np.float32)
        self.vad.reset_states()

    def _watchdog(self) -> None:
        """Notice a stalled mic, so Max can't go deaf without anyone noticing.

        Every few seconds, compare the samples received with what the mic should have sent.
        Under half for two checks in a row (or 10 s of pure digital silence) means the capture
        pipeline is stuck: raise MicStalled so Max restarts as a fresh process.
        """
        elapsed = time.monotonic() - self._watch_t
        if elapsed < 3.0:
            return
        rate = self._watch_n / elapsed
        peak, self._peak = getattr(self, "_peak", 0.0), 0.0
        self.health = {"rate": rate, "peak": max(peak, self.health.get("peak", 0.0) if hasattr(self, "health") else 0.0),
                       "vad": getattr(self, "_vad_max", 0.0)}
        self._silent_s = (getattr(self, "_silent_s", 0.0) + elapsed) if peak < 1e-5 else 0.0
        if self._silent_s >= 10:
            raise MicStalled("mic is sending pure silence")
        if rate < SR * 0.5:
            self._slow = getattr(self, "_slow", 0) + 1
            print(f"   [ears] mic slow ({rate:.0f} of {SR} samples/s)", flush=True)
            if self._slow >= 2:
                raise MicStalled(f"mic stalled ({rate:.0f} of {SR} samples/s)")
        else:
            self._slow = 0
        self._watch_t, self._watch_n = time.monotonic(), 0

    def take_health(self) -> dict:
        """Mic stats since the last call (for Max's periodic health line), then reset them."""
        h = getattr(self, "health", {"rate": 0.0, "peak": 0.0, "vad": 0.0})
        self.health = {"rate": h["rate"], "peak": 0.0, "vad": 0.0}
        self._vad_max = 0.0
        return h

    def _read(self) -> Optional[np.ndarray]:
        """Next mic chunk as mono float32, or None if nothing is waiting."""
        s = self.media.get_audio_sample()
        if s is None:
            return None
        return s.mean(axis=1) if s.ndim == 2 else s

    def listen(self, on_speech_start: Callable[[], None] | None = None,
               should_stop: Callable[[], bool] | None = None) -> Optional[np.ndarray]:
        """Block until one utterance is captured; return its audio (float32, 16 kHz)."""
        self._buf = getattr(self, "_buf", np.zeros(0, dtype=np.float32))
        preroll = int(0.3 * SR)
        end_frames = int(config.END_OF_SPEECH_MS / 1000 * SR / FRAME)
        max_frames = int(config.MAX_SPEECH_S * SR / FRAME)
        speech: list[np.ndarray] = []
        history: list[np.ndarray] = []
        silence = 0
        in_speech = False

        self._watch_t, self._watch_n = time.monotonic(), 0
        while True:
            if should_stop and should_stop():
                return None
            self._watchdog()
            chunk = self._read()
            if chunk is None:
                time.sleep(0.005)
                continue
            self._watch_n += len(chunk)
            self._peak = max(getattr(self, "_peak", 0.0), float(np.abs(chunk).max()) if len(chunk) else 0.0)
            self._buf = np.concatenate([self._buf, chunk.astype(np.float32)])
            while len(self._buf) >= FRAME:
                frame, self._buf = self._buf[:FRAME], self._buf[FRAME:]
                prob = self.vad(torch.from_numpy(frame), SR).item()
                self._vad_max = max(getattr(self, "_vad_max", 0.0), prob)
                if not in_speech:
                    history.append(frame)
                    history = history[-(preroll // FRAME):]
                    if prob >= config.VAD_THRESHOLD:
                        in_speech, speech, silence = True, list(history), 0
                        if on_speech_start:
                            on_speech_start()
                    continue
                speech.append(frame)
                silence = silence + 1 if prob < config.VAD_THRESHOLD - 0.15 else 0
                if silence >= end_frames or len(speech) >= max_frames:
                    audio = np.concatenate(speech)
                    self.vad.reset_states()
                    if len(audio) - silence * FRAME < config.MIN_SPEECH_MS / 1000 * SR:
                        in_speech, history = False, []
                        continue  # too short: a click or cough
                    return audio

    def transcribe(self, audio: np.ndarray) -> str:
        """Speech -> text with Whisper (normalised audio, hallucinated segments dropped)."""
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if peak > 0:
            audio = audio / peak * 0.9  # robot mic is quiet; normalise for Whisper
        result = self.whisper.transcribe(
            audio,
            path_or_hf_repo=config.WHISPER_MODEL,
            language="en",
            initial_prompt="Hey Max. " + ", ".join(config.KNOWN_NAMES) + ".",   # helps Whisper spell names
            condition_on_previous_text=False,
            temperature=0.0,
        )
        # Drop hallucinated segments (Whisper's "repeat forever" glitch on noise).
        good = [seg["text"] for seg in result.get("segments", [])
                if seg.get("compression_ratio", 0) < 2.4 and seg.get("no_speech_prob", 0) < 0.8]
        return collapse_repeats(" ".join(good).strip())


def collapse_repeats(text: str) -> str:
    """'I'm going to put it... I'm going to put it... x20' -> first occurrence only."""
    import re
    words = text.split()
    for n in range(3, 12):
        for i in range(len(words) - 3 * n):
            phrase = words[i:i + n]
            if words[i + n:i + 2 * n] == phrase and words[i + 2 * n:i + 3 * n] == phrase:
                j = i + n
                while words[j:j + n] == phrase:
                    j += n
                return collapse_repeats(" ".join(words[:i + n] + words[j:]))
    return re.sub(r"\s+", " ", text).strip()
