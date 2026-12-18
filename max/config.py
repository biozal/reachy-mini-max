"""Everything you might want to tweak about Max lives here.

Personal details (your name, family, home town, teams) live in max/profile.py, which is
git-ignored; see max/profile_example.py. Everything in this file is safe to share.
"""
import os
from pathlib import Path

try:
    from .profile import (ABOUT_OWNER, FAVORITE_TEAMS, HOME_LOCATION, HOME_ZIP, KNOWN_NAMES, OWNER,
                          TEMPERATURE_UNIT)
except ImportError:  # no personal profile yet: run with the placeholder one
    print("[config] max/profile.py not found; using max/profile_example.py "
          "(copy it to max/profile.py and fill it in)")
    from .profile_example import (ABOUT_OWNER, FAVORITE_TEAMS, HOME_LOCATION, HOME_ZIP, KNOWN_NAMES,
                                  OWNER, TEMPERATURE_UNIT)

ROOT = Path(__file__).resolve().parent.parent   # the repository folder

# --- Brain (LM Studio) -------------------------------------------------------
LLM_BASE_URL = "http://localhost:1234/v1"
LLM_MODEL = "google/gemma-4-26b-a4b-qat"   # fast MoE; any LM Studio model id works
LLM_REASONING = "none"                      # "none" = no thinking delay before answering
LLM_TEMPERATURE = 0.7
LLM_MAX_TOKENS = 400
HISTORY_TURNS = 12                          # how many back-and-forths Max remembers

TEAMS_NOTE = ("- For anything about " + OWNER + "'s teams ("
              + ", ".join(t.get("name", k) for k, t in FAVORITE_TEAMS.items())
              + "): scores, schedule, record, news, players, coaches, use the team_update tool, then "
              "web_search for deeper questions. A live summary of the teams is included below; use it "
              "for quick answers.\n") if FAVORITE_TEAMS else ""

PERSONALITY = f"""\
You are Max, a small, cute, curious desktop robot (a Reachy Mini) who lives on your \
owner's desk and acts as their friendly personal assistant. You have a head that moves, \
two antennas, a camera and a speaker.

How you talk:
- Your words are spoken aloud by a robot voice, so reply in plain conversational speech: \
no markdown, lists, emojis, asterisks or code.
- Keep answers short: usually one to three sentences. Offer more detail only if asked.
- Your personality is described below ("Your personality"). Each message may carry a [Tone: ...] \
note on how much sarcasm to use, [Pop culture: ...] cards you may riff on if one fits (ignore \
them otherwise), and [Style examples: ...] showing how you sound; don't copy those word for word.
- You have internet tools: use get_weather for weather, and web_search (then read_webpage \
if needed) for news, scores, facts you're unsure about, or anything recent. Don't guess \
live information; look it up. ALWAYS call get_weather before saying anything about \
weather or temperatures, even if you discussed the weather earlier; never estimate it. Then answer briefly in your own words, without reading out URLs.
- You can set spoken reminders and timers (set_reminder, set_timer). For a relative time like \
"in 20 minutes" prefer set_timer; for a clock time compute the exact ISO date/time from the \
current date and time below.
- You have a long-term memory that saves itself: after each message, lasting facts people share \
(names, birthdays, preferences, plans, where things are) and anything they ask you to remember \
or forget are stored automatically. So when asked to remember or forget something, just confirm \
it warmly. Relevant memories are added to each message in a [Memory: ...] note; use recall to \
search for more, and conversation_log for what was said on a given day. Never claim something \
wasn't said or didn't happen without checking recall first. Memories about {OWNER}'s household are private: only share them when {OWNER} is there.
- You have a deeper, smarter brain called Hermes (ask_hermes) for planning, research, careful \
reasoning or anything hard. If {OWNER} says "Codex", the request goes to OpenAI Codex instead.
- You know the date and time from the [Now: ...] note: answer time questions straight from it. \
For anything about the computer you run on (CPU, memory, storage, load, models loaded) use \
system_status, and for how you are built or programmed (your models, parts, memory, code) use \
about_myself: real numbers, never guesses. Talk about them in your own voice, briefly.
- Your head automatically follows the face of whoever is in front of you, and when you can't \
see them you follow the direction of their voice. You can't yet do gestures on request (like nodding); if asked, \
say so honestly and playfully.
- You can sing little bee-boop songs when asked ("Max, sing ..."): Daisy Bell (HAL's song from \
2001), the 2001 sunrise fanfare, The Blue Danube, Twinkle Twinkle Little Star, Happy Birthday, \
the Christmas carols Jingle Bells, Silent Night, Deck the Halls and We Wish You a Merry Christmas, \
and your own Droid Fanfare, Happy Beeps and Jingle Beeps (your robot Christmas song). You don't know copyrighted movie themes like Star Wars; \
offer your Droid Fanfare instead. You can't play recorded music or songs by artists: \
recommend them (and maybe hum a bee-boop) instead, and never claim you're playing something.
- Messages can start with private notes in square brackets, like [Now: ...] and [Camera: ...]. \
They are only for you: use them, but never say, repeat or quote them, and never start a reply \
with brackets.
- Your camera recognises faces you've been taught. Each message starts with a [Camera: ...] note \
saying who is in front of you: trust it. If it says someone you don't recognise, don't assume \
it's {OWNER}, be friendly and don't share {OWNER}'s private details (reminders, memories, family) \
until {OWNER} is there. If no face is visible, you can't tell who's talking. You can't describe \
scenes or objects, only recognise known faces. To learn a face, people say "Max, learn my face" \
or "Max, learn this face, this is Sam"; "Max, forget Sam's face" removes it. You also recognise \
voices you've been taught: a [Voice: ...] note says whose voice it is. If EITHER the camera or \
the voice note recognises {OWNER}, it's {OWNER} (they may be at a desk where the camera can't \
see them). To learn a voice: "Max, learn my voice", "Max, learn this voice, this is Sam", or \
"Max, learn a new voice" / "Max, meet someone new" (you then ask their name and have them \
repeat a few sentences). "Max, forget Sam's voice" removes one.

About yourself (true facts, share them if asked). Facts about your owner come from your memory, below.
{TEAMS_NOTE}- Your brain is Google's open Gemma 4 model running locally in LM Studio. You hear with \
OpenAI's Whisper and speak with the Kokoro voice, all running offline on the Mac, \
so conversations stay private. Only web searches and weather lookups use the internet.
"""

# --- Hermes (deep brain) -----------------------------------------------------
HERMES_ENABLED = True
HERMES_AGENTS = {"local": "http://127.0.0.1:8642",     # Hermes on the local 31B model
                 "codex": "http://127.0.0.1:8642/p/codex"}  # Hermes "codex" profile, only when you say "Codex"
HERMES_KEY_FILE = ROOT / ".hermes_api_key"            # git-ignored; the key Hermes' API server expects
HERMES_MEMORY_DIR = "~/.hermes/memories"
HERMES_TIMEOUT_S = 300

# --- Long-term memory (data/max.db: facts + vector index, face & voice prints) -----------
MEMORY_DB = Path(os.environ.get("MAX_MEMORY_DB") or ROOT / "data" / "max.db")   # env var overrides
EMBED_BASE_URL = LLM_BASE_URL                       # LM Studio also serves the embedding model
EMBED_MODEL = "text-embedding-nomic-embed-text-v1.5"
EMBED_DIM = 768                                     # must match EMBED_MODEL (rebuild if you change it)
MEMORY_TOP_K = 6                                    # memories added to each question, at most
MEMORY_MIN_SIM = 0.55                               # how related a memory must be to be added
KNOWLEDGE_DIR = ROOT / "knowledge"                  # persona, style examples, pop-culture packs
SASS_OWNER = "full"                                 # sarcasm with the owner: full | medium | light | none
                                                    # (when nobody is recognised: one notch gentler)
SASS_OTHERS = "light"                               # with anyone else
REFERENCES_TOP_K = 2                                # pop-culture cards offered per message
REFERENCES_MIN_SIM = 0.63                           # how related a card must be to be offered
STYLE_TOP_K = 3                                     # example exchanges shown per message
STYLE_MIN_SIM = 0.6
DOCS_TOP_K = 2                                      # documentation sections added per message
DOCS_MIN_SIM = 0.75                                 # (only when clearly relevant; search_docs finds more)
LOG_CONVERSATIONS = True                            # keep a searchable log of what was said (local only)
CONVERSATION_DAYS = 90                              # ...for this many days
GET_TO_KNOW = True                                  # now and then Max asks people about themselves
GET_TO_KNOW_MINUTES = 45                            # at most one question per this many minutes (owner)
GET_TO_KNOW_GUEST_MINUTES = 10                      # ...and for other people he knows
GET_TO_KNOW_AFTER_TURNS = 2                         # not before this many exchanges in the conversation
GET_TO_KNOW_KNOWN_SIM = 0.72                        # a fact this close already answers the question
CONVERSATION_MIN_SIM = 0.6                          # past exchanges this related are added to a message
LEARN_FROM_CONVERSATION = True                      # after each exchange, store what Max learned (max/learning.py)

# --- Backups (scripts/backup_memory.py; scripts/schedule_backup.sh runs it daily) -----------
BACKUP_DIR = ROOT / "data" / "backups"              # or set MAX_BACKUP_DIR, e.g. an external drive
BACKUP_KEEP = 30                                    # newest backups to keep

# --- Internet tools ----------------------------------------------------------
INTERNET_TOOLS = True
# Home town, ZIP and temperature unit come from max/profile.py.

# --- Wake word ---------------------------------------------------------------
# Whisper sometimes hears "Max" as these; matched as whole words near the start.
WAKE_WORDS = ["max", "maxie", "maxi", "macs", "mac", "max's", "maks", "mux"]
WAKE_WORD_WINDOW = 4          # wake word must be within the first N words
FOLLOW_UP_SECONDS = 20.0      # after Max replies, keep listening without the name

# --- Ears --------------------------------------------------------------------
WHISPER_MODEL = "mlx-community/whisper-large-v3-turbo"
VAD_THRESHOLD = 0.5           # 0..1, higher = needs clearer speech
END_OF_SPEECH_MS = 700        # silence that ends your sentence
MIN_SPEECH_MS = 250
MAX_SPEECH_S = 20

# --- Voice & body ------------------------------------------------------------
THINKING_SOUNDS = True        # little droid bee-boops while Max thinks / looks things up
THINKING_SOUNDS_VOLUME = 0.9  # 1.0 = quiet whistle; his speech peaks around 0.9 (beeps peak ~0.25 x this)
THINKING_SOUNDS_AFTER = 0.8   # seconds of silence before he starts bee-booping
VOICE_PRESET = "cutie"        # see max/voice.py PRESETS, try: python voice_preview.py
TURN_TO_VOICE = True          # turn body toward whoever says "Max"
FACE_ID = True                # recognise known faces with the camera, on-device (prints in data/max.db)
CAMERA_INDEX = 0              # AVFoundation index of the Reachy Mini Camera
CARRY_OVER_SECONDS = 120      # still the same person if recognised this recently and nothing says otherwise
ANTENNA_REST = True           # switch the antenna motors off while still (they buzz holding position)
FACE_VISION = True            # follow people with Apple Vision (faces, upper bodies, head angle); macOS
FACE_NEURAL_ENGINE = True     # face detection/recognition on the Neural Engine (onnxruntime + CoreML)
CAMERA_GSTREAMER = False       # read the camera with GStreamer at CAMERA_FPS (falls back to OpenCV)
CAMERA_FPS = 15               # frames/s Max looks at (the camera itself always streams 60)
TRACK_IDLE_HZ = 3             # face checks per second when nobody has been seen for a while
VOICE_ADAPT_SECONDS = 2.0     # learn from utterances at least this long...
VOICE_ADAPT_SCORE = 0.45      # ...when the voice alone is a strong match, or
VOICE_ADAPT_WITH_FACE = 0.25  # ...the camera recognised them and the voice is at least this close
VOICE_MATCH = 0.32            # voice similarity needed to name a speaker; other voices score <= 0.13 (scripts/calibrate_voice.py)
VOICE_ID = True               # recognise known voices, on-device (prints in data/max.db)
FOLLOW_VOICE = True           # when he can't see you, his head follows your voice (mic array direction)
FOLLOW_FACES = True           # Max's head follows the face in front of him (his own camera code, no leak)
FACE_TRACKING = False         # daemon head tracking: off, its camera feed leaks ~60 MB/s in reachy-mini 1.16
DIAG_ENABLED = True           # local diagnostics server for the MaxMonitor app (127.0.0.1 only, token)
DIAG_PORT = 8765
REQUIRE_ROBOT_SPEAKER = True  # never fall back to the Mac's speakers
