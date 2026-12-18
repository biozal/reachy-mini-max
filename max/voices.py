"""Max's voice recognition: who is talking, from how they sound, fully on this Mac.

Each utterance is turned into a 192-number "voiceprint" by SpeechBrain's ECAPA speaker model
(models/spkrec-ecapa-voxceleb, ~40 ms on the CPU). Known voices are stored only as those numbers
in data/max.db (max/memory.py): no recordings are kept.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "models" / "spkrec-ecapa-voxceleb"
OLD_NPZ = ROOT / "data" / "voices.npz"   # pre-database storage, imported once
SR = 16000
MIN_SECONDS = 1.0     # shorter utterances don't say enough about a voice
WINDOW_S = 3.0        # enrolment audio is cut into windows of this length
KEEP = 80             # voiceprints kept per person
AUTO_KEEP = 40        # voiceprints Max picked up by himself in conversation (separate, newest kept)
AUTO_SUFFIX = "~auto" # how those are stored in the database (never shown as a person)
REDUNDANT = 0.92      # an auto print this close to one we have adds nothing


class Voices:
    """Voice recognition: ECAPA voiceprints, matched against people Max has been taught."""
    def __init__(self):
        import torch
        from speechbrain.inference.speaker import EncoderClassifier

        self._torch = torch
        self._model = EncoderClassifier.from_hparams(source=str(MODEL_DIR), savedir=str(MODEL_DIR),
                                                     run_opts={"device": "cpu"})
        self._lock = threading.Lock()
        self.known: dict[str, list[np.ndarray]] = {}   # taught on purpose ("learn my voice")
        self.auto: dict[str, list[np.ndarray]] = {}    # picked up while talking (see adapt())
        for name, embs in self._load().items():
            if name.endswith(AUTO_SUFFIX):
                self.auto[name[:-len(AUTO_SUFFIX)]] = embs
            else:
                self.known[name] = embs

    def embed(self, audio: np.ndarray) -> np.ndarray | None:
        """Voiceprint of one stretch of speech (16 kHz float32), or None if too short."""
        if len(audio) < MIN_SECONDS * SR:
            return None
        x = self._torch.from_numpy(np.ascontiguousarray(audio, dtype=np.float32))[None]
        with self._lock, self._torch.inference_mode():
            e = self._model.encode_batch(x).squeeze().cpu().numpy()
        return e / (np.linalg.norm(e) + 1e-9)

    def closest(self, audio: np.ndarray) -> tuple[str | None, float]:
        """Most similar known voice and its similarity, whatever the score; (None, 0.0) if n/a."""
        if not self.known:
            return None, 0.0
        e = self.embed(audio)
        if e is None:
            return None, 0.0
        return self.closest_emb(e)

    def closest_emb(self, e: np.ndarray) -> tuple[str | None, float]:
        """closest() for a voiceprint already computed."""
        best, best_s = None, -1.0
        for name, embs in self.known.items():
            embs = embs + self.auto.get(name, [])
            sims = sorted((float(np.dot(v, e)) for v in embs), reverse=True)
            s = float(np.mean(sims[:3]))          # average of the 3 closest: steadier than the max
            if s > best_s:
                best, best_s = name, s
        return best, best_s

    def identify(self, audio: np.ndarray) -> tuple[str | None, float]:
        """(name or None, similarity): a name only if it clears config.VOICE_MATCH."""
        from . import config
        name, s = self.closest(audio)
        return (name, s) if name and s >= config.VOICE_MATCH else (None, max(s, 0.0))

    def score(self, audio: np.ndarray) -> str:
        """'voice ~Sam 0.31' for calibration logs ('' if nothing to compare)."""
        name, s = self.closest(audio)
        return f"voice ~{name} {s:.2f}" if name else ""

    def enroll(self, name: str, clips: list[np.ndarray]) -> int:
        """Add voiceprints from these clips (cut into ~3 s windows); return how many were added."""
        got = []
        win = int(WINDOW_S * SR)
        for clip in clips:
            starts = range(0, max(1, len(clip) - win // 2), win) if len(clip) > win else [0]
            for i in starts:
                e = self.embed(clip[i:i + win])
                if e is not None:
                    got.append(e)
        if len(got) >= 3:
            self.known[name] = (self.known.get(name, []) + got)[-KEEP:]
            self._save()
        return len(got)

    def adapt(self, name: str, audio: np.ndarray) -> bool:
        """Add a voiceprint of someone Max is already sure about (keeps him in tune with the room,
        the mic and the person's everyday voice). Returns True if it was kept."""
        if name not in self.known:
            return False
        e = self.embed(audio)
        if e is None:
            return False
        have = self.known[name] + self.auto.get(name, [])
        if have and max(float(np.dot(v, e)) for v in have) >= REDUNDANT:
            return False
        self.auto[name] = (self.auto.get(name, []) + [e])[-AUTO_KEEP:]
        self._save()
        return True

    def forget(self, name: str) -> bool:
        """Delete a person's voiceprints; True if they were known."""
        self.auto.pop(name, None)
        if self.known.pop(name, None) is None:
            return False
        self._save()
        return True

    def _load(self) -> dict[str, list[np.ndarray]]:
        """Known voices from Max's memory database (importing an old data/voices.npz once)."""
        from .memory import get_memory
        mem = get_memory()
        mem.import_npz("voice", OLD_NPZ)
        return mem.load_prints("voice")

    def _save(self) -> None:
        """Store known voices in Max's memory database."""
        from .memory import get_memory
        prints = {k: v for k, v in self.known.items() if v}
        prints.update({k + AUTO_SUFFIX: v for k, v in self.auto.items() if v and k in self.known})
        get_memory().save_prints("voice", prints)


def describe(name: str | None, score: float, enrolled: bool) -> str:
    """One line for the brain about whose voice this is."""
    if not enrolled:
        return ""
    if name:
        return f"[Voice: the speaker sounds like {name}.]"
    return "[Voice: you don't recognise this voice.]"
