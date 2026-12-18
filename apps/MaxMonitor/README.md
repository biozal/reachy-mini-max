# Max Monitor

<img src="Icon/AppIcon-1024.png" width="128" alt="Max Monitor icon: a robot head with a camera-lens eye and a heartbeat line">

A small macOS app that shows what's happening inside Max while he runs: what his camera sees and
what he makes of it, what he's doing and hearing, his live log, and what he remembers. It can
also put him down for a nap and wake him up.

Max Monitor never opens the camera or the microphone itself. Everything comes from a small
diagnostics server inside Max (`max/diag.py`) that only this Mac can reach.

## Build and run

Needs macOS 14 or later and Xcode installed (SwiftUI's `@State` and `@Observable` macros ship
with Xcode, not with the command-line tools; the build script uses Xcode's toolchain on its own,
without changing `xcode-select`).

```sh
apps/MaxMonitor/build_app.sh             # → apps/MaxMonitor/build/MaxMonitor.app
apps/MaxMonitor/build_app.sh --install   # …and copy it to ~/Applications
open ~/Applications/MaxMonitor.app
```

The app is ad-hoc signed, which is enough to run it on the Mac that built it. Start Max first
(`./run_max.sh`): until he's running, the app shows an orange "Max isn't running" bar and keeps
trying to connect every second.

## What it shows

### Live

The camera picture, at about 6 frames a second, with Max's detections drawn on it:

| Box | Meaning |
|---|---|
| Green | A face he's following (Apple Vision), with its head angle (`yaw`) |
| Blue | A person's upper body (used to aim when the face is turned away) |
| Yellow + name + score | A face he recognized (SFace similarity, 0.40 or more is a match) |
| Orange + "?" | A face he can't judge yet: turned away or too far (not a stranger) |
| Red | A face he doesn't know |

**Max's view (brightened)** shows the image the way his face finders see it: the robot's camera
under-exposes indoors, so Max lifts dark frames before looking for faces. Turn it off for the
raw picture. During a nap the camera is off and the picture says so.

The status panel beside it:

- **State**: listening, transcribing, deciding, answering, asleep, or napping (with the time
  he'll wake up).
- **Nap**: pick the minutes and press **Nap** (mic muted in hardware, camera off). While he
  naps, **Wake up** ends it early.
- **Hearing**: mic level and speech probability over the last 30 s, samples per second (about
  16,000 when the mic is healthy), where voices come from, and the last voice ID with its score.
- **Seeing**: camera state and frame age, when he last saw a face, who his last look found, and
  where his head is pointing.
- **Last reply**: Whisper time, time to first words and first sound, and total.
- **Max himself**: CPU (percent of one core), memory, which language model he uses, and whose
  faces and voices he knows.

### Log

Everything Max prints, live (the last 5,000 lines). Filters:

| Filter | Shows |
|---|---|
| Conversation | What was said, his replies, timings, speech that wasn't for him |
| Who | Face and voice recognition, voice direction |
| Memory | Facts learned, recalled conversations, get-to-know questions, references and docs used |
| Health | The 30-second health lines, naps, camera and mic switching |
| Problems | Errors, warnings, mic restarts, anything that failed |

Search narrows any filter. **Follow** keeps the newest line in view. **Copy shown** copies the
visible lines (handy for a bug report). If Max restarts, the log starts over.

### Memory

- **Facts**: everything he knows, pinned facts first. Type something and press Return to search
  by meaning (e.g. "favorite band"); the Match column is how close each fact is.
- **Conversations**: what was said over the last day, 3 days, week or month.

Memory is read-only here; change it with `scripts/manage_memory.py`.

## How it works

```
Max (python -m max.main)                         Max Monitor (SwiftUI)
  max/diag.py  ── 127.0.0.1:8765 ── token ──►    MaxStore polls:
    /status            (1 s)                       status → status panel
    /frame.jpg         (~6/s, Live tab only)       frame  → camera picture
    /log?since=N       (0.5 s)                     new lines → Log
    /memory/facts, /memory/conversations           on demand → Memory
    POST /nap, /wake                               buttons
```

- **Server** (`max/diag.py`): Python's `ThreadingHTTPServer` on 127.0.0.1 only, started by Max
  when `DIAG_ENABLED` is true (port `DIAG_PORT`, 8765). It copies everything Max prints into a
  buffer (`LogBuffer`), draws the overlays on the newest frame with OpenCV, and reads the memory
  database.
- **Overlays**: `max/faces.py` records what it tracked (`track_overlay`, about 10 times a
  second) and what its last recognition found (`look_overlay`, shown for 8 s); the server draws
  them in the frame's coordinates.
- **App** (`Sources/MaxMonitor`): `MaxClient.swift` (`MaxStore`: polling, decoding, nap/wake),
  `Models.swift` (the JSON shapes, all fields optional so an older or newer Max can't break
  the app), `LiveView.swift`, `LogView.swift`, `MemoryView.swift`, `MaxMonitorApp.swift`
  (window and the Live / Log / Memory switcher).

## Security and privacy

The camera picture, the log and the memory are as private as Max himself, so:

- The server listens on **127.0.0.1** only: other computers can't reach it.
- Every request needs the **token** in `~/.max_diag_token`, created by Max with permissions 600
  (only your user can read it), and checked in constant time. Other users on the Mac can't use it.
- It can't switch the mic or camera **on**, can't change memory and can't make Max say anything.
  The only actions are nap and wake.
- The app sends nothing anywhere else and stores nothing.

To switch the server off, set `DIAG_ENABLED = False` in `max/config.py`. To change the token,
delete `~/.max_diag_token` and restart Max (then reopen the app).

## Troubleshooting

| What you see | Why / what to do |
|---|---|
| "Max isn't running (or his diagnostics are off)" | Start Max; check his log for `✓ Diagnostics for MaxMonitor`. Another program on port 8765 stops the server from starting (`[diag] couldn't start…`): change `DIAG_PORT` here and in `MaxClient.swift`. |
| "No ~/.max_diag_token yet" | Max creates it when he starts. |
| "Max rejected the token" | The token changed: reopen the app. |
| Picture black or very dark | Turn on **Max's view**; the room may be too dark for faces. |
| "Camera off: Max is napping" | He's napping; press **Wake up** or wait. |
| No boxes | No face or body in view, or recognition hasn't run recently (it runs when someone talks). |

Check the server without the app:

```sh
T=$(cat ~/.max_diag_token)
curl -s -H "Authorization: Bearer $T" http://127.0.0.1:8765/status | python3 -m json.tool
```

## App icon

The icon (`Icon/AppIcon.icns`) is drawn in code by `Icon/draw_icon.swift`: a little robot head
with a camera-lens eye, antennas and a heartbeat line. After changing the drawing, run
`Icon/make_icon.sh` (renders 1024 px, scales every size with `sips`, packs it with `iconutil`),
then rebuild the app.

## Adding something

1. Record the value on Max's side (usually a `self.diag_…` attribute in `max/main.py`) and add
   it to `_status()` in `max/diag.py`.
2. Add it as an **optional** property of `MaxStatus` in `Models.swift` (snake_case in JSON
   becomes camelCase automatically).
3. Show it in `StatusPanel` (`LiveView.swift`), rebuild with `build_app.sh --install`.
4. Keep the server watch-only: no new endpoint may switch the mic or camera on, change
   memory, or make Max speak.
