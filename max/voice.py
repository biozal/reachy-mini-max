"""Max's voice: Kokoro TTS (offline) + a cute robot effect."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly, butter, sosfilt
from fractions import Fraction

MODELS = Path(__file__).resolve().parent.parent / "models"


@dataclass
class VoicePreset:
    """Settings for one voice: Kokoro base voice, pitch/speed and the robot effects."""
    voice: str = "af_sky"     # Kokoro base voice (or a blend like "af_sky:60,am_puck:40")
    pitch: float = 1.25       # >1 = higher pitch (tempo is preserved)
    speed: float = 1.05       # talking speed
    ring_hz: float = 40.0     # ring-modulator frequency (metallic buzz)
    ring_mix: float = 0.18    # 0 = none, 1 = full robot
    comb_ms: float = 4.0      # short metallic resonance delay
    comb_mix: float = 0.25
    gain: float = 0.9
    vibrato_hz: float = 0.0   # cute pitch wobble rate (0 = off)
    vibrato_ms: float = 0.0   # wobble depth (delay swing; ~1 ms = subtle, 2 ms = cartoon)
    bright_db: float = 0.0    # lift the highs a little (sparkle)
    # "Transformer" machinery (all off by default):
    comb_fb: float = 0.0      # feedback on the comb: >0 = ringing metal chest (keep < 0.7)
    flange_mix: float = 0.0   # sweeping jet "whoosh" (modulated 1-4 ms delay)
    flange_hz: float = 0.35
    double_mix: float = 0.0   # detuned second voice layered on top (mechanical doubling)
    crush_hold: int = 1       # sample-and-hold factor: 2 = 8 kHz grit, 3 = ~5 kHz grit
    crush_bits: int = 0       # 0 = off; 6-8 bits = digital crunch
    reverb_mix: float = 0.0   # a hair of room: 0.1 = subtle
    reverb_s: float = 0.3     # reverb tail length


PRESETS: dict[str, VoicePreset] = {
    "sparky":  VoicePreset(voice="af_sky", pitch=1.25, ring_mix=0.18),
    "bolt":    VoicePreset(voice="am_puck", pitch=1.30, ring_hz=55, ring_mix=0.25, comb_ms=3.0),
    "pixel":   VoicePreset(voice="af_nicole", pitch=1.20, ring_hz=30, ring_mix=0.12, comb_mix=0.15),
    "beep":    VoicePreset(voice="af_heart", pitch=1.35, ring_hz=70, ring_mix=0.35, comb_ms=2.5, comb_mix=0.35),
    "buddy":   VoicePreset(voice="am_michael", pitch=1.40, ring_hz=45, ring_mix=0.20),
    "classic": VoicePreset(voice="bm_fable", pitch=1.15, ring_hz=60, ring_mix=0.45, comb_ms=5.0, comb_mix=0.35),
    # Cuter takes on sparky: higher, much less buzz, a little wobble and sparkle.
    # cutie + increasing amounts of Transformers-style machinery.
    "cutie_bot":  VoicePreset(voice="af_sky", pitch=1.33, speed=1.08, ring_hz=50, ring_mix=0.12,
                              comb_ms=3.0, comb_mix=0.25, comb_fb=0.35, flange_mix=0.30, double_mix=0.25,
                              vibrato_hz=5.5, vibrato_ms=0.7, bright_db=3),
    "cutie_tron": VoicePreset(voice="af_sky", pitch=1.30, speed=1.08, ring_hz=60, ring_mix=0.18,
                              comb_ms=2.6, comb_mix=0.35, comb_fb=0.5, flange_mix=0.45, double_mix=0.35,
                              crush_hold=2, crush_bits=8, vibrato_hz=5.5, vibrato_ms=0.5, bright_db=3),
    "cutie_prime": VoicePreset(voice="af_sky", pitch=1.25, speed=1.05, ring_hz=75, ring_mix=0.25,
                               comb_ms=2.2, comb_mix=0.45, comb_fb=0.6, flange_mix=0.6, flange_hz=0.5,
                               double_mix=0.5, crush_hold=2, crush_bits=7, vibrato_ms=0.0, bright_db=2),
    "cutie":   VoicePreset(voice="af_sky", pitch=1.28, speed=1.08, ring_hz=30, ring_mix=0.07,
                           comb_ms=3.0, comb_mix=0.10, vibrato_hz=5.5, vibrato_ms=0.9, bright_db=3,
                           reverb_mix=0.12, reverb_s=0.3),
    "cutie_dry": VoicePreset(voice="af_sky", pitch=1.33, speed=1.08, ring_hz=30, ring_mix=0.07,
                             comb_ms=3.0, comb_mix=0.10, vibrato_hz=5.5, vibrato_ms=0.9, bright_db=3),
    "cutie_room": VoicePreset(voice="af_sky", pitch=1.33, speed=1.08, ring_hz=30, ring_mix=0.07,
                              comb_ms=3.0, comb_mix=0.10, vibrato_hz=5.5, vibrato_ms=0.9, bright_db=3,
                              reverb_mix=0.2, reverb_s=0.4),
    "sprout":  VoicePreset(voice="af_sky:60,af_nicole:40", pitch=1.40, speed=1.10, ring_hz=28, ring_mix=0.05,
                           comb_ms=2.5, comb_mix=0.08, vibrato_hz=6.0, vibrato_ms=1.2, bright_db=4),
    "bubbles": VoicePreset(voice="af_heart:50,af_sky:50", pitch=1.45, speed=1.12, ring_hz=35, ring_mix=0.10,
                           comb_ms=2.0, comb_mix=0.12, vibrato_hz=7.0, vibrato_ms=1.6, bright_db=4),
}


class Voice:
    """Max's voice: Kokoro text-to-speech, pitched up, then robot effects; mono float32 out."""
    def __init__(self, preset: VoicePreset | str = "sparky", out_sr: int = 16000):
        from kokoro_onnx import Kokoro

        self.tts = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
        self.preset = PRESETS[preset] if isinstance(preset, str) else preset
        self.out_sr = out_sr

    def _style(self, voice: str):
        """Support blends like 'af_sky:60,am_puck:40'."""
        if "," not in voice and ":" not in voice:
            return voice
        total, acc = 0.0, None
        for part in voice.split(","):
            name, _, w = part.partition(":")
            w = float(w or 1)
            style = self.tts.get_voice_style(name.strip()) * w
            acc = style if acc is None else acc + style
            total += w
        return acc / total

    def synthesize(self, text: str) -> np.ndarray:
        """Return mono float32 audio at self.out_sr."""
        p = self.preset
        # Speak slower by `pitch`, then resample faster by `pitch` -> higher pitch, same tempo.
        audio, sr = self.tts.create(text, voice=self._style(p.voice), speed=p.speed / p.pitch, lang="en-us")
        audio = np.asarray(audio, dtype=np.float32)

        # Pitch up + resample to output rate in one step.
        frac = Fraction(self.out_sr / (sr * p.pitch)).limit_denominator(200)
        audio = resample_poly(audio, frac.numerator, frac.denominator).astype(np.float32)
        return self._robotize(audio)

    def _robotize(self, x: np.ndarray) -> np.ndarray:
        """Apply the preset's effects (ring mod, doubling, comb, flanger, grit, vibrato, sparkle, reverb)."""
        p, sr = self.preset, self.out_sr
        t = np.arange(len(x)) / sr
        # Ring modulation: classic robot buzz, mixed in lightly so words stay clear.
        if p.ring_mix > 0:
            x = (1 - p.ring_mix) * x + p.ring_mix * x * np.sin(2 * np.pi * p.ring_hz * t) * 1.6
        idx = np.arange(len(x))
        # Detuned doubling: a copy with a slowly drifting delay (slightly off pitch) = layered machine voice.
        if p.double_mix > 0:
            dd = (6 + 4 * np.sin(2 * np.pi * 0.8 * t)) / 1000 * sr
            x = x + p.double_mix * np.interp(idx - dd, idx, x, left=0.0)
        # Comb filter: tinny "speaking from a metal body" resonance; with feedback it rings.
        if p.comb_mix > 0:
            d = max(1, int(sr * p.comb_ms / 1000))
            if p.comb_fb > 0:
                from scipy.signal import lfilter
                a = np.zeros(d + 1); a[0], a[d] = 1.0, -p.comb_fb
                ring = lfilter([1.0], a, x) * (1 - p.comb_fb)
                x = (1 - p.comb_mix) * x + p.comb_mix * ring
            else:
                y = x.copy()
                y[d:] += p.comb_mix * x[:-d]
                x = y
        # Flanger: delay sweeping 1-4 ms, mixed back in = the jet "whoosh" of big robot voices.
        if p.flange_mix > 0:
            fd = (2.5 + 1.5 * np.sin(2 * np.pi * p.flange_hz * t)) / 1000 * sr
            x = x + p.flange_mix * np.interp(idx - fd, idx, x, left=0.0)
        # Digital grit: hold samples (lower sample rate) and/or fewer bits.
        if p.crush_hold > 1:
            x = np.repeat(x[::p.crush_hold], p.crush_hold)[:len(x)]
        if p.crush_bits > 0:
            x = x / (np.max(np.abs(x)) or 1.0)
            q = 2 ** (p.crush_bits - 1)
            x = np.round(x * q) / q
        # Vibrato: a modulated short delay makes the pitch wobble gently (cartoon-robot bounce).
        if p.vibrato_hz > 0 and p.vibrato_ms > 0:
            depth = p.vibrato_ms / 1000 * sr
            pos = np.arange(len(x)) - depth * (1 + np.sin(2 * np.pi * p.vibrato_hz * t)) / 2
            x = np.interp(pos, np.arange(len(x)), x, left=0.0).astype(np.float32)
        # Sparkle: a gentle high-shelf (parallel high-passed copy) so he sounds brighter, smaller.
        if p.bright_db > 0:
            hi = sosfilt(butter(2, 2500, "highpass", fs=sr, output="sos"), x)
            x = x + (10 ** (p.bright_db / 20) - 1) * hi
        # A hair of reverb: convolve with a short, soft, exponentially fading noise "room".
        if p.reverb_mix > 0:
            from scipy.signal import fftconvolve
            n = int(sr * p.reverb_s)
            rng = np.random.default_rng(7)                      # same room every time
            ir = rng.standard_normal(n) * np.exp(-6.9 * np.arange(n) / n)   # -60 dB at the end
            ir[: int(sr * 0.012)] = 0                           # 12 ms pre-delay keeps words crisp
            wet = fftconvolve(x, ir)
            wet = np.pad(wet, (0, max(0, len(x) + n - len(wet))))[: len(x) + n]
            wet *= (np.max(np.abs(x)) or 1.0) / (np.max(np.abs(wet)) or 1.0)
            x = np.concatenate([x, np.zeros(n)])
            x = (1 - p.reverb_mix) * x + p.reverb_mix * wet
        # Gentle high-pass to remove boominess (small robot = small speaker).
        x = sosfilt(butter(2, 150, "highpass", fs=sr, output="sos"), x)
        peak = np.max(np.abs(x)) or 1.0
        return (x / peak * p.gain).astype(np.float32)
