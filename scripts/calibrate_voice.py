"""How well does Max tell voices apart? Scores the people he knows against many *other* voices.

Max's speech engine (Kokoro) ships ~50 voices. Each says a few sentences; every clip is scored
against the voices Max has learned, exactly as when someone talks to him. Those are all
impostor scores (none of them is the person), so the highest of them shows how low VOICE_MATCH
can safely go. Compare with the person's own scores in Max's log ("sounds like: ... (score ...)").

    .venv/bin/python scripts/calibrate_voice.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from max import config  # noqa: E402
from max.voices import SR, Voices  # noqa: E402

SENTENCES = [
    "Hey Max, what's the weather going to be like this afternoon?",
    "I think we should look at the code again before we push it.",
    "Can you remind me to call my mom when I get home tonight?",
    "That movie was way better than I expected, honestly.",
]


def main() -> None:
    from kokoro_onnx import Kokoro
    from scipy.signal import resample_poly

    models = Path(__file__).resolve().parent.parent / "models"
    tts = Kokoro(str(models / "kokoro-v1.0.onnx"), str(models / "voices-v1.0.bin"))
    voices = Voices()
    if not voices.known:
        sys.exit("Max hasn't learned anyone's voice yet (say \"Max, learn my voice\").")
    names = sorted(tts.get_voices())
    en = [v for v in names if v[:2] in ("af", "am", "bf", "bm")]   # English voices
    print(f"Known voices: {', '.join(f'{n} ({len(e)} + {len(voices.auto.get(n, []))} auto)' for n, e in voices.known.items())}")
    print(f"Scoring {len(en)} other voices x {len(SENTENCES)} sentences…\n")
    rows = []
    for v in en:
        best = []
        for s in SENTENCES:
            audio, sr = tts.create(s, voice=v, speed=1.0, lang="en-us")
            audio = resample_poly(audio, SR, sr).astype(np.float32)
            e = voices.embed(audio)
            if e is not None:
                best.append(voices.closest_emb(e))
        top = max(best, key=lambda x: x[1])
        rows.append((v, top[0], top[1], float(np.mean([b[1] for b in best]))))
    rows.sort(key=lambda r: -r[2])
    for v, n, hi, mean in rows[:10]:
        print(f"  {v:14} closest to {n:10} highest {hi:.2f}  average {mean:.2f}")
    scores = np.array([r[2] for r in rows])
    print(f"\nImpostor scores: highest {scores.max():.2f}, 95th percentile {np.percentile(scores, 95):.2f}, "
          f"median {np.median(scores):.2f}")
    print(f"VOICE_MATCH is {config.VOICE_MATCH}: {int((scores >= config.VOICE_MATCH).sum())} of {len(scores)} "
          f"other voices would be mistaken for someone Max knows.")


if __name__ == "__main__":
    main()
