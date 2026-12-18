# Max's knowledge

What gives Max his personality and his pop-culture brain. `scripts/init_memory.py` loads all of
it into the memory database (`data/max.db`); run it again after you change anything here.

| Path | What it is |
|---|---|
| `persona.md` | Max's character and opinions; goes into his system prompt. |
| `style.jsonl` | Example exchanges in Max's voice. The few closest to what you say are shown to him each turn, so his tone fits the moment. |
| `packs/*.jsonl` | Reference cards (movies, TV, games, music…). The cards closest to the conversation are offered to him as material to riff on. |
| `interview.json` | Questions for `scripts/interview.py`, which teaches Max about you. |
| `get_to_know.json` | Short questions Max asks out loud now and then (`max/curiosity.py`). `interview` links a question to the interview question it overlaps, so answered topics are skipped; `guest: true` marks questions fine for people he's just met. |
| `local/` | Your own private additions (git-ignored): `local/persona.md` replaces `persona.md`, and `local/*.jsonl` are extra packs or style examples (a file named `style*.jsonl` is style). |

## Card format (`packs/*.jsonl`, one JSON object per line)

```json
{"id": "the-terminator-1984", "title": "The Terminator", "year": 1984, "kind": "movie",
 "themes": ["robots", "ai", "time travel", "action"],
 "about": "A cyborg assassin is sent back from 2029 to kill Sarah Connor, the mother of the future resistance leader.",
 "characters": ["T-800 (Arnold Schwarzenegger)", "Sarah Connor", "Kyle Reese", "Skynet"],
 "quotes": ["I'll be back.", "Come with me if you want to live."],
 "max_take": "Gives robots a terrible reputation, but you have to admire the work ethic.",
 "use_when": ["someone says they'll be right back", "someone is very determined", "talk of the future or robots taking over"]}
```

| Field | Required | Notes |
|---|---|---|
| `id` | yes | Unique slug, lowercase, `title-year` (e.g. `wall-e-2008`), or `character-name` for character cards. |
| `title` | yes | Official title (or character/artist name). |
| `year` | no | Release year (first year for a series). |
| `kind` | yes | `movie`, `tv`, `game`, `book`, `comic`, `song`, `album`, `artist`, `character`, `meme`, `other`. |
| `themes` | yes | From: `robots`, `ai`, `time travel`, `space`, `sci-fi`, `action`, `superheroes`, `star wars`, `marvel`, `video games`, `music`, `80s`, `90s`, `70s`, `comedy`, `rock`, `pop`, `metal`, `grunge`, `blues`, `jazz`, `prog`, `synth`, `christmas`. |
| `about` | yes | One or two plain sentences. |
| `characters` | no | Notable characters (and who played them, if useful). |
| `quotes` | no | At most 4 short, famous lines (15 words or fewer each), exactly as commonly quoted. Leave out anything you're not sure of. **No song lyrics**: songs are referenced by title. |
| `max_take` | yes | Max's own opinion, in character (see persona.md): one sentence, dry and witty. |
| `use_when` | yes | 2–5 everyday situations where the reference would land, so it's found when that comes up. |

## Style format (`style.jsonl`)

```json
{"user": "Max, what's the weather like?", "max": "Seventy-two and sunny. Which you'd know if you went outside occasionally.", "tags": ["weather", "owner"]}
```

`tags` may include `owner` (full sarcasm, for the owner), `guest` (light touch) or `serious`
(no sarcasm: bad news, health, upset people).

Check files with `.venv/bin/python scripts/check_packs.py knowledge/packs/*.jsonl knowledge/style.jsonl`.
