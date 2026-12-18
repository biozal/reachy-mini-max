---
name: max-overview
description: How Max (the local voice assistant for the Reachy Mini robot) is put together - the pipeline from microphone to speaker, what each module does, where data lives, and which other skill covers each area. Start here before changing anything in this repo.
---

# Max: how everything fits together

Max turns a Reachy Mini Lite (USB) desk robot into a private voice assistant that answers to
"Max". Everything that hears, thinks, speaks and recognizes people runs on the Mac. The
internet is only used for lookups someone asks for (weather, web, sports, web pages).

## One conversation turn

```
robot mic ─► ears.py: Silero VAD finds speech ─► mlx-whisper turns it into text
                │
                ├─ faces.py looks (twice: when speech starts and when it ends)
                ├─ voices.py scores the voice (ECAPA)            ─► "who's talking" notes
                ▼
main.py: wake word ("Max", or any follow-up within 20 s) ─► commands (sing, learn face/voice,
         sleep, nap, forget...) or brain.reply()
                ▼
brain.py: system prompt (persona + pinned facts + team summary, cached by LM Studio)
          + history + this message with private notes ([Now], [Camera], [Voice], [Memory],
          [Pop culture], [Style examples], [Get to know]...)
          ─► LM Studio (gemma-4-26b) streams the answer; tool calls run in between
                ▼
voice.py: Kokoro TTS + robot effect, sentence by sentence ─► robot speaker only
                ▼
learning.py (background): what's worth remembering ─► memory.py (SQLite + sqlite-vec)
```

The body (`body.py`) runs all the time beside this: one 30 Hz motion stream for head and
antennas, face following, voice-direction following, gestures and thinking beeps.

## Modules

| File | Job |
|---|---|
| `max/main.py` | Main loop, commands, audio playback, health log, songs, face/voice learning, naps |
| `max/ears.py` | Mic capture, VAD, Whisper, mic watchdog |
| `max/brain.py` | Prompt building, notes, streaming, tool loop, Hermes/Codex hand-off, history |
| `max/tools.py` | Tool schemas and dispatcher (`run_tool`) |
| `max/self_status.py` | `system_status` and `about_myself` tools |
| `max/sports.py` | ESPN scores/news, team summary in the system prompt |
| `max/reminders.py` | Reminders and timers (`data/reminders.json`) |
| `max/hermes_link.py` | Optional deep brain (Hermes Agent on a bigger local model) |
| `max/voice.py` | Kokoro TTS and voice presets |
| `max/body.py` | Motion stream, following, gestures, antenna rest |
| `max/faces.py`, `face_vision.py`, `face_ane.py` | Camera, Apple Vision following, YuNet/SFace on the Neural Engine |
| `max/voices.py` | Voiceprints, recognition, automatic adaptation |
| `max/memory.py` | The database: facts, knowledge, conversations, people, prints |
| `max/learning.py` | After-each-exchange fact extraction |
| `max/curiosity.py` | Get-to-know questions |
| `max/naptime.py`, `max/mic.py` | Parsing nap requests; hardware mic mute |
| `max/songs.py` | Bee-boop songs |
| `max/diag.py` | Diagnostics server for the Max Monitor app (127.0.0.1:8765, token in `~/.max_diag_token`) |
| `apps/MaxMonitor/` | SwiftUI diagnostics app (Live camera + status, Log, Memory); `build_app.sh --install` |
| `max/config.py` | Every setting |
| `max/profile.py` | The owner's private details (git-ignored; template `profile_example.py`) |
| `knowledge/` | Persona, style examples, pop-culture packs, interview and get-to-know questions |
| `scripts/` | Setup, memory management, interview, docs ingest, backups, calibration, wake |

## Where data lives (all git-ignored)

- `data/max.db`: everything Max learned (facts, conversation log, people, face and voice prints)
  plus the knowledge index rebuilt from `knowledge/` at startup.
- `data/reminders.json`, `data/backups/`.
- `models/`: Kokoro, YuNet, SFace, ECAPA (downloaded by `scripts/setup.sh`).
- `max/profile.py`, `.hermes_api_key`, `knowledge/local/`: personal.

## Which skill to read next

| Task | Skill |
|---|---|
| Start/stop/restart Max, tests, live tests with a person | `max-run-and-test` |
| Facts, learning, interview, get-to-know, backups | `max-memory` |
| Faces and voices: recognition, enrollment, thresholds | `max-recognition` |
| Persona, style examples, packs, songs, tone | `max-personality` |
| Prompt layout, tools, reply speed, Hermes | `max-brain-and-speed` |
| Motors, camera, mic, naps, daemon quirks | `max-body-and-hardware` |
| What's private, committing, pushing, security | `max-privacy-and-release` |
