# Max: a private, local voice assistant for Reachy Mini

Max turns a [Reachy Mini](https://huggingface.co/reachy-mini) desk robot into a cute personal
assistant that answers to its name. Everything that hears, thinks and speaks runs **on your
Mac**: speech recognition, the language model, the voice, and face and voice recognition. Only
the lookups you ask for (weather, web search, sports scores) use the internet.

It was built for a Reachy Mini **Lite** (USB) on an Apple Silicon Mac, but most of it should
carry over to other setups.

## What Max can do

- **Talk**: say "Max, …" and he answers out loud in a cute robot voice. Keep talking for 20 s
  after a reply and you don't need to repeat his name. He answers sentence by sentence as he
  thinks, so replies start quickly.
- **Look things up**: weather (Open-Meteo), web and news search (DuckDuckGo), reading web pages,
  and live scores, schedules and news for your favorite football teams (ESPN).
- **Reminders and timers**: "Max, remind me at 6 to call Sam", "Max, set a pizza timer for 12 minutes".
- **Deeper brain (optional)**: hard questions, planning and long-term memory go to
  [Hermes Agent](https://github.com/NousResearch/hermes-agent) running a larger local model.
  Saying "Codex" sends the request to an OpenAI Codex profile instead.
- **See who's there**: his head **follows you** (Apple Vision finds faces and upper bodies, even
  turned away), and he recognizes faces he's been taught (YuNet + SFace on the Neural Engine). A
  face that's turned or too far away counts as "can't tell yet", never as a stranger.
- **Hear who's talking**: recognizes voices he's been taught (SpeechBrain ECAPA voiceprints) and
  keeps learning them as you talk; his head **turns toward your voice** when he can't see you.
- **Get to know you**: a typed interview, plus now and then a get-to-know question out loud
  ("What's the best concert you've ever been to?"). Everything he learns goes into his memory
  and comes back whenever it's relevant.
- **Know himself**: the time and date, live CPU, memory and storage of the Mac he runs on, the AI
  models loaded, and how he is built ("Max, what models do you run on?").
- **Nap**: "Max, sleep for 10 minutes" switches his mic and camera **off** (handy while a video
  plays), and he wakes up by himself.
- **Privacy-aware**: he only shares your private details (reminders, memories, family) when the
  camera or the voice recognition says it's you.
- **Personality**: a sarcastic little robot and a friend, a bit like Rocky from *Project Hail
  Mary*. Droid "bee-boops" while he thinks, antenna wiggles, a curious head tilt, and bee-boop
  **songs**, Christmas carols included ("Max, sing Jingle Bells").

## How it fits together

```
 robot mic ──► Ears (Silero VAD → Whisper) ──► Max main loop ──► Brain (Gemma via LM Studio)
                         │                         │    ▲             │  tools: weather, search,
 mic array direction ──► Body (head/antennas) ◄────┤    │             │  teams, reminders, Hermes
 camera ──► Eyes (YuNet/SFace) ── who's there ─────┤    │             ▼
 voiceprints ◄── Voices (ECAPA) ── who's talking ──┘    └──── Voice (Kokoro + robot effects) ──► robot speaker
```

| Module | What it does |
|---|---|
| `max/main.py` | The main loop: listen → transcribe → wake word → commands or answer. Owns the robot's audio, health log, songs, and face/voice learning. |
| `max/ears.py` | Mic audio → speech segments (Silero VAD) → text (mlx-whisper). Includes a watchdog: if the mic stalls, Max exits and `run_max.sh` starts him fresh. |
| `max/brain.py` | Streams answers from the local LLM, runs tool calls, hands off to Hermes/Codex, keeps short-term history. |
| `max/tools.py` | The LLM's tools: weather, web search, read web page, plus the tool schemas. |
| `max/sports.py` | ESPN public API: team records, live games, schedules, news; keeps a short summary in the prompt. |
| `max/reminders.py` | Reminders and timers saved to `data/reminders.json`. |
| `max/hermes_link.py` | Bridge to Hermes Agent's local OpenAI-compatible API. |
| `max/voice.py` | Kokoro text-to-speech plus the robot effects; voice presets. |
| `max/body.py` | One 30 Hz motion stream for head and antennas: face/voice following, gestures, thinking beeps. |
| `max/memory.py` | Long-term memory: SQLite + sqlite-vec database `data/max.db` (facts, knowledge, conversations, people, face and voice prints). |
| `knowledge/` | Max's persona, style examples, pop-culture packs, interview and get-to-know questions (see below). |
| `max/learning.py` | After each exchange, decides what to add, update or delete in memory. |
| `max/curiosity.py` | Get-to-know questions: when to ask, what's been asked, what's already known. |
| `max/faces.py` | Camera reader, face detection and recognition (prints stored in `data/max.db`); camera off/on for naps. |
| `max/face_vision.py` | Apple Vision (PyObjC): faces, upper bodies and head angle, for following. |
| `max/face_ane.py` | YuNet and SFace run with onnxruntime + CoreML on the Neural Engine. |
| `max/voices.py` | Voice recognition, with automatic learning during conversation (prints stored in `data/max.db`). |
| `max/self_status.py` | The `system_status` and `about_myself` tools. |
| `max/naptime.py` | Understands "sleep for 10 minutes" / "until 3 pm" for naps. |
| `max/mic.py` | Mutes the mic array in hardware during naps (and unmutes it at startup if a nap was cut short). |
| `max/diag.py` | Local diagnostics server for the Max Monitor app (status, camera with overlays, log, memory, nap/wake). |
| `apps/MaxMonitor/` | The SwiftUI Max Monitor app. |
| `max/songs.py` | Bee-boop song synthesizer and songbook. |
| `max/config.py` | All the settings. |
| `max/profile_example.py` | Template for your private `max/profile.py`. |

## Requirements

- A Reachy Mini (Lite/USB tested), plugged in and powered.
- An Apple Silicon Mac. 64 GB runs both brains together; a 32 GB Mac can run
  without the Hermes model.
- [uv](https://docs.astral.sh/uv/) (`brew install uv`).
- [LM Studio](https://lmstudio.ai) with its `lms` command-line tool, and these models downloaded:
  - `google/gemma-4-26b-a4b-qat`: Max's fast brain (any tool-calling model works; set `LLM_MODEL`)
  - `google/gemma-4-31b-qat`: only if you use Hermes
  - `text-embedding-nomic-embed-text-v1.5`: small (84 MB) embedding model for Max's memory search
- Optional: [Hermes Agent](https://github.com/NousResearch/hermes-agent) installed at `~/.local/bin/hermes`.

## Setup

```sh
git clone https://github.com/biozal/reachy-mini-max.git
cd reachy-mini-max
./scripts/setup.sh          # Python env, packages, ~400 MB of models, creates max/profile.py
```

Then:

1. **Fill in `max/profile.py`**: your name, the people Max may hear named, a few facts Max may
   share, your home town for weather, and any teams to follow. This file is git-ignored.
2. **Hermes (optional)**: run `hermes gateway run` with its API server on port 8642, and put
   the API key it expects in `.hermes_api_key` (git-ignored). Without Hermes, set
   `HERMES_ENABLED = False` in `max/config.py`.
3. **Quit the Reachy Mini Control app** if it's open. (`run_max.sh` does this for you; see
   troubleshooting.)

## Running

```sh
./run_max.sh
```

This starts the LM Studio server and loads the models, starts Hermes and the robot daemon if
they aren't running, then starts Max. Stop with Ctrl-C.

Every 30 s Max logs a health line: what he's doing, mic rate and level (or `mic OFF` during a
nap), faces seen and the camera's frame age, head angle, voice direction, CPU and memory. If he
ever goes quiet, that line shows why. Each reply also logs where the time went:
`⏱ from end of speech to brain`, `notes` (memory search) and `model first token`.

`run_max.sh` refuses to start a second Max (two copies fight over the motors and shake the
robot). It also keeps him running: if he crashes, is killed, or exits because his mic stalled,
it starts him again (at most 5 times in 10 minutes). Every exit is noted in
`data/max_exits.log`, and a hard crash leaves Python stack traces in `data/crash_traces.log`.
To stop him, press Ctrl-C, or `pkill -f run_max.sh; pkill -INT -f "^python -m max\.main"`
(the wrapper first, so it doesn't start him again).

## Max Monitor (diagnostics app)

A small macOS app that shows what's going on inside Max while he runs:

- **Live**: what his camera sees, with what he detected drawn on it (faces he's following, bodies,
  who he recognized, "can't tell yet" faces), optionally brightened the way his face finders see
  it; plus his state, mic level, voice direction and voice ID, last look, reply timings, CPU and
  memory, and **Nap** / **Wake** buttons.
- **Log**: everything Max prints, live, with search and filters (conversation, who, memory,
  health, problems).
- **Memory**: the facts he knows (searchable by meaning) and the conversation log.

```sh
apps/MaxMonitor/build_app.sh --install      # builds MaxMonitor.app into ~/Applications (needs Xcode)
open ~/Applications/MaxMonitor.app
```

The app gets everything from a small diagnostics server inside Max (`max/diag.py`), reachable
only from this Mac (127.0.0.1) and only with the token Max writes to `~/.max_diag_token`
(readable by you alone). The app never opens the camera or microphone itself. Turn the server
off with `DIAG_ENABLED = False`.
Everything it shows, how it works, security and troubleshooting:
[apps/MaxMonitor/README.md](apps/MaxMonitor/README.md).

## Talking to Max

| Say | What happens |
|---|---|
| "Max, what's the weather tomorrow?" | Weather at home (or "…in Chicago") |
| "Max, how did my team do?" | Team summary, scores, schedule, news |
| "Max, remind me at 6 pm to call Sam" / "set a timer for 10 minutes" | Spoken reminder later |
| "Max, remember that Sam's birthday is May 3rd" | Saved to long-term memory |
| "Actually, my favorite pizza is Hawaiian now" / "forget my pizza preference" | Memory updated / deleted |
| "Max, when is Sam's birthday?" | Answered from memory |
| "Max, ask Codex to …" | Sends the request to the Codex agent |
| "Max, learn my face" / "learn this face, this is Sam" / "forget Sam's face" | Face recognition: he turns toward your voice, waits until he really sees your face, then asks you to look straight, left, right and up |
| "Max, learn my voice" / "learn a new voice" / "meet someone new" / "forget Sam's voice" | Voice recognition: he asks the name, has the person repeat a few short 3-word phrases and answer a few easy questions, then tests himself |
| "Max, ask me something" / "get to know me" | A get-to-know question right away |
| "Max, what time is it?" / "how hard is the Mac working?" / "how are you programmed?" | Time, live system readings, and how he's built |
| "Max, sing Daisy" / "sing Jingle Bells" / "sing me a song" | Bee-boop songs |
| "Max, start over" | Clears the conversation |
| "Max, go to sleep" … "Max!" | Sleep (still listening for his name) and wake up |
| "Max, sleep for 10 minutes" / "take a nap until 3 pm" / "turn off your mic for half an hour" | Nap: mic muted in hardware and camera **off**, then he wakes up by himself. `scripts/nap_max.sh 10` does the same without a word (handy before playing a video); `scripts/wake_max.sh` wakes him early |

**Songs**: Daisy Bell (HAL's song from *2001*), the *2001* sunrise fanfare, The Blue Danube,
Twinkle Twinkle Little Star, Happy Birthday, the carols Jingle Bells, Silent Night, Deck the Halls
and We Wish You a Merry Christmas, and three originals: "Droid Fanfare", "Happy Beeps" and
"Jingle Beeps".
Movie themes that are still under copyright aren't included; ask for one and Max plays his
own fanfare instead.

## Personality and teaching Max

Max's character is a sarcastic little robot who idolizes Rocky from *Project Hail Mary* (and talks
a bit like him: "Is good plan. Fist my bump."), plus R2-D2, BB-8 and Johnny 5, and who knows his
robots, AIs, time travel, sci-fi, 70s–90s music and video games. Four pieces make that up, all
in [`knowledge/`](knowledge/README.md):

| Piece | What it does |
|---|---|
| `knowledge/persona.md` | His character and opinions, in the system prompt. Edit it, or put your own in `knowledge/local/persona.md` (git-ignored). |
| `knowledge/style.jsonl` | Example exchanges in his voice. The 3 closest to what you say are shown to him each turn, so his tone fits the moment without repeating himself. |
| `knowledge/packs/*.jsonl` | Pop-culture cards: robots, AI, time travel, sci-fi/action, games, music. Each has a summary, famous lines, Max's own take and the situations it fits; the closest ones (if close enough) are offered to him as material. |
| Tone | A `[Tone: …]` note per message: full sarcasm for the owner (`SASS_OWNER`), a light touch for anyone else (`SASS_OTHERS`), one notch gentler when he can't tell who's talking. |

**Teach Max about you** with the interview, a typed Q&A (questions in `knowledge/interview.json`).
Each answer becomes facts in his memory, and he may ask a follow-up. Skip with Enter; quit any
time and it resumes later. Max also asks questions himself (`knowledge/get_to_know.json`): at
most one every `GET_TO_KNOW_MINUTES` (45) for you and `GET_TO_KNOW_GUEST_MINUTES` (10) for other
people he recognizes, only in relaxed chat, never twice, and never one the interview or his
memory already answers.

```sh
.venv/bin/python scripts/interview.py                # you (the owner)
.venv/bin/python scripts/interview.py --name Sam     # someone else in the house
.venv/bin/python scripts/interview.py --section music
```

**Teach Max documentation** (your company's product docs, a repo's markdown, your notes). It's
split into sections, stored privately in `knowledge/local/` and searchable by Max, who also gets a
`search_docs` tool ("Max, how does Acme handle conflicts?"):

```sh
.venv/bin/python scripts/ingest_docs.py add acme-docs --llms-txt https://docs.acme.com/llms.txt \
    --description "Acme product documentation"
.venv/bin/python scripts/ingest_docs.py add acme-skills --git https://github.com/acme/skills.git \
    --include "skills/**/*.md" --description "Acme's AI agent skills"
.venv/bin/python scripts/ingest_docs.py add notes --dir ~/Notes --include "**/*.md"
.venv/bin/python scripts/ingest_docs.py refresh     # pull fresh copies of everything
```

**Add your own knowledge**: write cards in the same format into `knowledge/local/` (private) or
`knowledge/packs/` (shared), check them with `scripts/check_packs.py`, and run
`scripts/init_memory.py` to load them (only new or changed cards are processed).

## Memory

Everything Max learns lives in one file, `data/max.db` (git-ignored): a SQLite database with the
[sqlite-vec](https://github.com/asg017/sqlite-vec) extension for vector search.

| Table | Holds |
|---|---|
| `knowledge` + `knowledge_vectors` + `knowledge_fts` | Pop-culture cards, style examples and ingested docs from `knowledge/`, kept apart from personal facts. Searched by meaning (vectors, one partition per kind) and by exact words (SQLite FTS5), so API names like `PN_COUNTER` are found too. |
| `facts` + `fact_vectors` | What Max knows, as sentences ("Sam's birthday is May 3rd."), with a 768-number embedding each for search. `source` says where a fact came from (`profile`, `hermes`, `learned`, `told`); `pinned` facts are always in his prompt. |
| `conversations` + `conversation_vectors` | A log of what was said (who, when, words, Max's reply), searchable by meaning or by day, kept `CONVERSATION_DAYS` (90) days. Turn it off with `LOG_CONVERSATIONS = False`. |
| `people`, `face_prints`, `voice_prints` | Who he recognizes, as face and voice embeddings (never photos or recordings). |
| `meta` | Schema version and the embedding model used. |

**How he learns.** After each exchange, a small background request to the local model looks at
what was said and at related memories, and returns facts to add, update or delete. So
"remember that…", corrections ("it's Hawaiian now") and things mentioned in passing ("by the
way, Sam's birthday is March 14th") are all stored, while questions and small talk aren't.
The log shows `🧠 + / ~ / -` lines when memory changes. Turn it off with `LEARN_FROM_CONVERSATION`.

**Answers to his questions.** The learning step sees what Max just said, so a short answer to his
question ("Journey, for sure") becomes a fact ("Sam's favorite band is Journey."). How someone
wants him to answer ("give me the weather in Celsius too") is saved the same way.

**How he remembers.** Before each answer, the facts closest to your question (cosine similarity
over `MEMORY_MIN_SIM`, at most `MEMORY_TOP_K`) are added in a `[Memory: …]` note, and he can
search more with his `recall` tool. Past exchanges that are clearly related come along as
`[Earlier conversations: …]`, and `conversation_log` answers "what did we talk about yesterday?".
Embeddings come from the local embedding model in LM Studio, so nothing leaves the Mac.

**Seeing and fixing what he knows** (safe while he's running):

```sh
.venv/bin/python scripts/manage_memory.py stats
.venv/bin/python scripts/manage_memory.py facts --source learned   # what he picked up on his own
.venv/bin/python scripts/manage_memory.py search "Sam birthday"
.venv/bin/python scripts/manage_memory.py edit 12 "Sam's birthday is May 4th."
.venv/bin/python scripts/manage_memory.py delete 12
.venv/bin/python scripts/manage_memory.py pin 12                   # always in his prompt
.venv/bin/python scripts/manage_memory.py log --days 1             # today's conversations
.venv/bin/python scripts/manage_memory.py forget-log --all         # erase the conversation log
```

**Building the database** (setup.sh does this; safe to run any time):

```sh
.venv/bin/python scripts/init_memory.py            # create/update: pins the facts in max/profile.py,
                                                   # imports Hermes memories and old .npz prints
.venv/bin/python scripts/init_memory.py --list     # show everything Max knows
.venv/bin/python scripts/init_memory.py --reindex  # re-embed all facts after changing EMBED_MODEL
```

**Backups.** Safe while Max is running (SQLite online backup plus an integrity check). Each
backup is a folder with what Max *learned* (`max.db`: facts, conversations, people, face and
voice prints), `reminders.json`, `profile.py` and a compressed copy of `knowledge/local/`; the
newest `BACKUP_KEEP` (30) are kept. Knowledge is left out of `max.db` because it's rebuilt from
its files (Max does it at startup), which keeps a backup around 5 MB. A restore therefore
re-embeds the knowledge once, which takes a few minutes with LM Studio running.

```sh
.venv/bin/python scripts/backup_memory.py          # back up now (to data/backups/)
./scripts/schedule_backup.sh                       # every day at 03:30 (launchd); --status, --remove
MAX_BACKUP_DIR=/Volumes/Backup/max ./scripts/schedule_backup.sh   # back up to another drive
.venv/bin/python scripts/restore_memory.py latest  # restore (stop Max first; the old db is kept)
```

The database location can be changed with the `MAX_MEMORY_DB` environment variable.
`data/backups/` is inside `data/`, so it isn't in git. For protection against a disk failure, point
`MAX_BACKUP_DIR` at another drive or a synced folder.

## Configuration

Settings live in `max/config.py`. The most useful ones:

| Setting | Meaning |
|---|---|
| `LLM_MODEL`, `LLM_BASE_URL` | Which LM Studio model and server Max thinks with |
| `VOICE_PRESET` | His voice (`cutie` by default). Hear them all with `python voice_preview.py` |
| `THINKING_SOUNDS`, `THINKING_SOUNDS_VOLUME`, `THINKING_SOUNDS_AFTER` | The bee-boops while he thinks |
| `FOLLOW_FACES`, `FOLLOW_VOICE`, `TURN_TO_VOICE` | Head following |
| `FACE_ID`, `VOICE_ID`, `VOICE_MATCH` | Recognition on/off and how sure voice recognition must be |
| `FACE_VISION`, `FACE_NEURAL_ENGINE` | Apple Vision following, and face models on the Neural Engine |
| `VOICE_ADAPT_SECONDS`, `VOICE_ADAPT_SCORE`, `VOICE_ADAPT_WITH_FACE` | When he learns more of a voice during conversation |
| `CARRY_OVER_SECONDS` | How long a recognised speaker stays "still talking" for short replies like "okay" |
| `ANTENNA_REST`, `TRACK_IDLE_HZ` | Antenna motors off while still; face checks per second when nobody's around |
| `GET_TO_KNOW`, `GET_TO_KNOW_MINUTES`, `GET_TO_KNOW_GUEST_MINUTES` | His get-to-know questions |
| `WAKE_WORDS`, `FOLLOW_UP_SECONDS` | Wake word variants and the follow-up window |
| `HERMES_ENABLED`, `INTERNET_TOOLS` | Optional deep brain and online tools |
| `EMBED_MODEL`, `MEMORY_TOP_K`, `MEMORY_MIN_SIM`, `LEARN_FROM_CONVERSATION` | Long-term memory |
| `LOG_CONVERSATIONS`, `CONVERSATION_DAYS`, `CONVERSATION_MIN_SIM` | The conversation log |
| `SASS_OWNER`, `SASS_OTHERS` | How sarcastic Max is with you and with everyone else |
| `REFERENCES_TOP_K`, `REFERENCES_MIN_SIM`, `STYLE_TOP_K` | How many pop-culture cards and style examples he's shown |
| `DOCS_TOP_K`, `DOCS_MIN_SIM` | Documentation sections added automatically when clearly relevant |
| `BACKUP_DIR`, `BACKUP_KEEP` | Where backups go and how many to keep |
| `REQUIRE_ROBOT_SPEAKER` | Refuse to play anything on the Mac's speakers |

**Tuning voice recognition:** for every sentence Max hears, the log shows a score such as
`voice ~Sam 0.41`. Set `VOICE_MATCH` between the scores of the person he should recognize and
everyone else (TV included). `scripts/calibrate_voice.py` scores dozens of synthetic voices
against the people he knows, to show how high strangers score. Teaching a voice from where that
person usually sits raises their scores, and he keeps learning while you talk.

## Privacy

- Audio, video, transcripts and conversations never leave the Mac. Only search words, town
  names, page URLs and team ids are sent to the web services above.
- Faces and voices are stored as **numbers only** (embeddings) in `data/max.db`, not as photos
  or recordings. Remembered facts and the conversation log (text, 90 days, `LOG_CONVERSATIONS`)
  are in the same file; delete it to make Max forget everything.
- Personal details live in `max/profile.py`; keys in `.hermes_api_key`. Both are git-ignored,
  as are `data/` and `models/`.
- Audio only ever plays on the robot's own speaker (`REQUIRE_ROBOT_SPEAKER`).

## Troubleshooting & known issues

- **The Reachy Mini Control app kills Max's daemon.** On startup it force-kills any daemon it
  didn't start. `run_max.sh` quits the app first; don't open it while Max is running.
- **Memory leak in reachy-mini 1.16.** While anything reads the daemon's camera feed, the daemon
  grows by about 60 MB/s. Max never uses that feed: he reads the camera himself, connects with
  `media_backend="no_media"` (the daemon releases the camera and mic) and runs the audio
  in-process. Re-check this if you upgrade the SDK.
- **Max stops hearing.** Two capturers on the robot mic used to leave GStreamer stuck in
  "Can't record audio fast enough". The daemon no longer captures, and `ears.py` restarts the
  mic if it stalls or sends silence. The health log shows the mic rate.
- **First answer after boot is slow.** The first request to a freshly loaded model can take a
  minute (GPU kernels compile, prompt cache is empty). Max sends a warm-up request at startup.
- **The robot can't hear itself.** The mic array cancels the robot speaker's own sound, so you
  can't test Max by playing speech through his speaker.
- **Face recognition needs light.** In a dark room the camera can't find faces; voice
  recognition and voice following still work.
- **Replies feel slow.** Check the `⏱` lines. The model's first token should take about a
  second. Anything in the system prompt that changes every message (a clock, "N minutes ago")
  breaks LM Studio's prompt cache and costs seconds; keep changing text in the per-message notes.
- **He reacts to a video or the TV.** Put him down for a nap: "Max, sleep for 10 minutes".
- **The antennas buzz.** They hunt around their target while holding still; `ANTENNA_REST`
  switches their motors off after 1.5 s at rest.
- **Shutting down can hang** on Ctrl-C (a background thread doesn't exit). Wait 30 s, then
  `pkill -9 -f "^python -m max\.main"`.

## Development

- Tests: `uv pip install -r requirements-dev.txt`, then `.venv/bin/python -m pytest -q`. They cover
  the memory database, knowledge loading, hybrid search, the conversation log, backup/restore,
  get-to-know questions, nap phrasing and the helpers, and need neither LM Studio nor the robot
  (embeddings are faked).
- **How everything works, in depth:** the skill files in [`.agents/skills/`](.agents/skills/)
  explain each part (architecture, running and testing, memory, recognition, personality,
  speed, body and hardware, privacy and releases). They use the open Agent Skills format, so
  coding agents such as Codex, Claude Code and Cursor load them automatically; people can read
  them too. [AGENTS.md](AGENTS.md) is the starting point for any agent (`CLAUDE.md` just points
  to it, and `.claude/skills` links to `.agents/skills`).
- Security: see [SECURITY.md](SECURITY.md) (Dependabot, pip-audit, CodeQL, secret scanning).
- `examples/hello_motion.py`: a minimal SDK motion test (with Max stopped).
- `voice_preview.py`: hear the voice presets and beeps on the robot's speaker.
- Logs go to the terminal. `run_max.sh` writes the daemon's log to `/tmp/max_daemon.log`.

## License

MIT, see [LICENSE](LICENSE). The model files have their own licenses: Kokoro (Apache-2.0),
Whisper (MIT), Gemma (Gemma terms), OpenCV Zoo YuNet/SFace (MIT/Apache-2.0), SpeechBrain
ECAPA (Apache-2.0).
