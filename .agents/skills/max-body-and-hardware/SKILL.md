---
name: max-body-and-hardware
description: The Reachy Mini side of Max - the motion stream, face and voice following, gestures, antenna rest, the camera and mic pipelines, naps with mic and camera off, the daemon and SDK quirks (camera memory leak, no_media, Control app), and audio routing to the robot speaker only. Use when touching motors, camera, microphone or the daemon.
---

# Body and hardware

## Robot and SDK

- Reachy Mini Lite (USB), `reachy-mini` SDK **pinned at 1.16.0**. The daemon runs a 50 Hz control
  loop; motor control and kinematics are Pollen's (partly Rust). Rewriting them isn't worth it:
  the daemon uses ~4% CPU.
- Max connects with `ReachyMini(media_backend="no_media")` and opens the mic and speaker
  **locally** (`_own_media`), so the daemon releases them. Two capturers on the USB mic used to
  leave GStreamer stuck ("Can't record audio fast enough").
- **Camera memory leak** in 1.16: anything reading the daemon's camera feed makes it grow ~60 MB/s.
  Max never uses it: `_skip_sdk_camera()` patches the SDK, he reads the camera himself, and
  daemon head tracking (`FACE_TRACKING`) stays off. Re-check after any SDK upgrade.
- The Reachy Mini Control app force-kills daemons it didn't start; `run_max.sh` quits it first.

## Motion (`max/body.py`)

One 30 Hz `set_target` stream owns head and antennas. Gestures (alert, thinking tilt, nods,
antenna wiggles) are offsets on top of following. Following: faces first (`TRACK_GAIN` 0.6,
`DEADBAND` 2.5°, compensating `CAMERA_LAG` with pose history), voice direction from the mic array
when no face was seen for `FACE_PRIORITY` (`VOICE_HOLD` 8 s). `hold_gaze(s)` keeps looking where he
is (used while learning a face). `sleep()`/`wake()` play the SDK moves and pause the stream.

**Antenna rest**: the antenna servos hunt a few encoder ticks around their target (an audible
buzz). With `ANTENNA_REST`, their torque is switched off after `ANTENNA_REST_AFTER` (1.5 s) still
and back on before any move.

**Shaking** has had two causes: two Max processes (see `max-run-and-test`) and antenna hunting.

## Audio

- Plays **only** on the robot's speaker; `REQUIRE_ROBOT_SPEAKER` refuses the Mac's speakers.
  Never play test audio through the Mac.
- The mic array cancels the robot's own speaker, so you can't test hearing by playing speech
  through him.
- `ears.py` watchdog: when under half the samples arrive for two 3-second checks in a row, or
  it's pure silence for 10 s, it raises `MicStalled` and Max exits with code 75; `run_max.sh`
  starts him again as a fresh process. **Never** call `stop_recording()`/`start_recording()` on
  the running pipeline: that left Max deaf and leaking, and on 2026-12-18 (right after macOS's
  audio system dropped every connection) he died with no error at all.

## Naps (`max/naptime.py`, `max/mic.py`, `Max.nap()`)

"Max, sleep for 10 minutes" / "take a nap until 3 pm" / "turn off your mic for an hour"
(10 s to 12 h; only counts as a command at the start of the sentence), or
`scripts/nap_max.sh [minutes]` (SIGUSR2). During a nap:

- **Mic muted in hardware**: the ReSpeaker's `AUDIO_MGR_MIC_GAIN` is set to 0 (saved to
  `data/mic_gain.json`, restored after; `mic.ensure_unmuted()` at startup fixes a mic left
  muted by a crash). **Never stop the SDK audio pipeline for this**: mic and speaker share ONE
  GStreamer pipeline (echo cancellation), and `stop_recording()`/`start_recording()` left Max
  deaf (mic zeroed) and leaking memory.
- `body.mic_off`: no direction-of-arrival polling.
- `eyes.camera_off()` releases the camera device (its light goes out); `camera_on()` reopens
  it. Both run on the main thread (where the camera was first opened), and frame reads are
  wrapped in `objc.autorelease_pool()` as a precaution: AVFoundation objects autoreleased on a
  thread without a pool would never be freed.
- Head down. He wakes on time or on SIGUSR1 (`scripts/wake_max.sh`). Reminders still play
  (the speaker is untouched).

Plain "go to sleep" is different: the mic stays on and his name wakes him.

Memory note: right after a start Max's memory climbs for a few minutes (models loading) and
levels off around 3.5–4 GB. Judge leaks only after that.

## Camera rest

With the GStreamer reader only, the stream stops after `CAMERA_REST_AFTER` (60 s) with nobody
seen or heard, and speech wakes it. The OpenCV reader keeps streaming (naps excepted).
