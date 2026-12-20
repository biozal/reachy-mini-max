---
name: max-run-and-test
description: Starting, stopping and restarting Max safely (never two copies), reading the health and timing log lines, running the test suite, and running live tests that need a person in front of the robot. Use whenever Max must be (re)started or a change must be verified.
---

# Running and testing Max

## Start

```sh
./run_max.sh > /tmp/max_run.log 2>&1 &     # or in a terminal: ./run_max.sh
```

`run_max.sh` starts the LM Studio server and loads the models, starts Hermes (if installed) and
the robot daemon, quits the Reachy Mini Control app (it kills other daemons), then runs
`python -m max.main`. Startup takes about 90 s; it's ready when the log shows
`👂 Listening…` and he says "Beep boop! Hi, I'm Max."

`run_max.sh` also **supervises** Max: if he exits for any reason other than a normal stop
(exit 0 from Ctrl-C/`pkill -INT`, 130, or 143 from SIGTERM), it starts him again after 5 s,
giving up after 5 restarts in 10 minutes. Exit 75 means his mic stalled and he asked for a
fresh start. Every exit is listed in `data/max_exits.log`; a hard crash (segfault, abort)
writes the Python stacks of all threads to `data/crash_traces.log`; SIGTERM prints
`⚠️ Max got SIGTERM`. Look there first when Max "just disappeared".

## Never run two Max processes

Two copies fight over the motors and the robot **shakes violently**. `run_max.sh` refuses to
start if `pgrep -f "^python -m max\.main"` finds one. Always use that anchored pattern: an
unanchored one also matches your own shell command.

## Safe restart

```sh
pkill -f "run_max.sh"        # FIRST: tell the supervisor to stop, or it restarts Max
pkill -INT -f "^python -m max\.main"
for i in $(seq 1 30); do pgrep -f "^python -m max\.main" >/dev/null || break; sleep 1; done
pgrep -f "^python -m max\.main" >/dev/null && { pkill -TERM -f "^python -m max\.main"; sleep 8; \
  pkill -9 -f "^python -m max\.main"; }
pgrep -f "max\.main|run_max" && echo "STILL RUNNING - do not start another"
./run_max.sh > /tmp/max_run.log 2>&1 &
```

Shutdown on Ctrl-C/SIGINT can hang (a background thread doesn't exit), which is why the
escalation to TERM and -9 is there. Check `pgrep` is empty before starting again. When the
user says "stop Max", stop any restart that's in progress too, or it will start him again.

## What the log tells you

- Health line every 30 s: state (`listening`, `answering`, `napping (mic and camera off)`),
  mic rate/peak/speech (or `mic OFF`), last face and camera frame age, head yaw, voice
  direction, CPU and memory. A 16k/s mic rate with peak 0.000 for a long time means a dead mic.
- Per reply: `⏱ from end of speech to brain`, `⏱ notes … · model first token …`, then
  `(whisper · first words · first sound · total)`.
- `👀 sees:`, `voice ~Name 0.xx`, `🧠 + / ~ / -` (memory changes), `🙋 asked` (get-to-know),
  `🗣 learned a little more of X's voice`, `💤` / `☀️` (naps).

## Max Monitor and the diagnostics server

`max/diag.py` tees everything Max prints into a 5,000-line buffer and serves, on 127.0.0.1:8765
with a bearer token from `~/.max_diag_token` (mode 600): `/status`, `/frame.jpg[?enhanced=1]`
(overlays drawn from `eyes.track_overlay` / `eyes.look_overlay`; 204 when the camera is off),
`/log?since=N`, `/memory/facts?q=`, `/memory/conversations?days=`, and `POST /nap?minutes=`,
`POST /wake`. Quick check without the app:

```sh
T=$(cat ~/.max_diag_token); curl -s -H "Authorization: Bearer $T" http://127.0.0.1:8765/status
```

The app (`apps/MaxMonitor`, SwiftUI, Swift package) builds with `apps/MaxMonitor/build_app.sh`
(`--install` copies it to ~/Applications). SwiftUI's macros need Xcode's toolchain; the script
sets `DEVELOPER_DIR` to /Applications/Xcode.app itself. When you add a field to `/status`, add
it (optional) to `MaxStatus` in `Models.swift` too. Keep the server read-only apart from nap/wake:
nothing in it may switch the mic or camera on, or change memory.

## Tests

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests
```

They need neither LM Studio nor the robot (embeddings are faked). Run them after every change.
Brain behaviour can be checked without the robot by importing `max.brain.Brain` and calling
`Brain().reply(text, seen="[Voice: the speaker sounds like Sam.]")` (needs LM Studio). Don't
write test facts into the real database, and use a made-up name (then clean up its `meta`
rows) when testing get-to-know questions.

## Live tests with a person

- Ask first; the person may be busy. Wait for "ready".
- Have **Max announce it out loud** (e.g. by a `say()` in the test, or by asking them to talk to
  him), wait until he has really found their face (`👀 sees:` / tracking), say when recording
  starts and ends. Silent tests confuse people, and a robot facing the empty room gives
  useless results.
- Use Max's real code paths (his Body tracking, his learning flows), not one-off shortcuts.
