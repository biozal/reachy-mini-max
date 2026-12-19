---
name: max-recognition
description: How Max follows people and recognizes faces and voices - Apple Vision following, YuNet and SFace on the Neural Engine, "unsure" looks, ECAPA voiceprints, thresholds and calibration, automatic voice learning, speaker carry-over, and the face and voice enrollment flows. Use when working on who Max thinks is talking.
---

# Following and recognizing people

## Faces (`max/faces.py`, `face_vision.py`, `face_ane.py`)

- **Camera**: OpenCV AVFoundation reader at 1080p/60, frames kept at `WORK_WIDTH` 960. A
  GStreamer reader exists (`CAMERA_GSTREAMER`) but found fewer faces in a dim room; it's off.
  Detecting at 480 px wide also lost faces across the room: keep `DETECT_WIDTH` 960.
- **Following**: Apple Vision (`FACE_VISION`) finds faces (with head yaw) and upper bodies;
  with no face it aims at the head end of a body. `find_face()` is detection only, ~10 Hz
  (3 Hz when nobody's been seen for `IDLE_AFTER`).
- **Recognition**: YuNet finds faces, SFace makes a 128-d embedding from an aligned 112×112
  crop, matched by cosine ≥ `MATCH` 0.40 against `face_prints`. With `FACE_NEURAL_ENGINE` both
  run via onnxruntime + CoreML on the Neural Engine (`face_ane.py`; identical results to
  OpenCV, ~4× less CPU). YuNet's ONNX input is fixed 640×640, so the frame is tiled.
- **Unsure, not stranger**: a face turned more than `TURNED_DEG` (Vision yaw, or a nose-offset
  heuristic), or narrower than `MIN_FACE_PX`, is marked `unsure` with a reason. The camera
  note then says "there's a face, but … you can't tell who it is yet. That is not a stranger."
- `look()` runs twice per utterance (speech start and end); `_who()` keeps the most
  informative look (named > clear unknown > unsure).

**Learning a face** ("Max, learn my face"): Max turns toward the voice direction, holds his
gaze (`body.hold_gaze`), says "let me find you. Look at me." and waits up to 8 s for a real
face. If none, he says honestly whether the face is too small/dark or not visible. Then
`_learn_face_views`: straight, left, right, chin up, collecting many prints (newest 120 kept).

## Voices (`max/voices.py`)

- ECAPA-TDNN (SpeechBrain, CPU) → 192-d voiceprint per ~3 s window. Score = mean of the top 3
  cosine similarities to a person's prints. A name is given at ≥ `VOICE_MATCH` (0.32).
- `scripts/calibrate_voice.py` scores dozens of Kokoro voices (strangers) against known people:
  strangers scored ≤ 0.13, the owner 0.55–0.73 after training. Never set `VOICE_MATCH` near
  stranger scores (it would hand private info to the wrong person).
- **Automatic adaptation**: utterances ≥ `VOICE_ADAPT_SECONDS` whose voice scores ≥
  `VOICE_ADAPT_SCORE`, or ≥ `VOICE_ADAPT_WITH_FACE` when the camera also recognized the person,
  add a print under `Name~auto` (up to 40, near-duplicates ≥ 0.92 skipped). Runs in a thread.
- **Learning a voice** ("learn my voice" / "meet someone new"): asks the name, then 9 short
  phrases of about 3 words (a missed one is retried once; phrases are joined in threes for
  embedding), then 4 easy questions answered freely (listens across pauses, ~8 s), then a
  self-test on a held-back clip with spoken feedback. Long repeat-after-me sentences were
  rejected by users: keep phrases to ~3 words.

## Putting it together

- Notes for the brain: `[Camera: …]`, `[Voice: the speaker sounds like Name.]`.
- **Carry-over** (`CARRY_OVER_SECONDS` 120): if nothing identifies the speaker of a short
  reply ("Okay.") but someone was recognized recently, the note says it's still them.
- Private details are only shared when camera or voice identify the owner; unknown speakers get
  a gentler tone and no private info.
- `learning.speaker_from()` / `_confirmed()` read these notes to decide whose fact it is.
