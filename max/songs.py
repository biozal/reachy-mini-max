"""Max's bee-boop songs: tunes played in a little droid's whistle voice.

Only public-domain melodies (Daisy Bell, the 2001 fanfare, The Blue Danube, Twinkle Twinkle,
Happy Birthday, and traditional Christmas carols) and Max's own originals. Movie themes still under copyright aren't included.

Each note = a droid "bee": scoops up into pitch, a little 2nd/3rd harmonic like a tiny speaker,
vibrato on long notes, and a soft edge so notes pop rather than click.
"""
from __future__ import annotations

import random
import re

import numpy as np

_NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _freq(note: str) -> float:
    """Note name like 'C#5' -> frequency in Hz."""
    m = re.fullmatch(r"([A-G])([#b]?)(\d)", note)
    n = _NOTE[m[1]] + {"#": 1, "b": -1, "": 0}[m[2]] + 12 * (int(m[3]) + 1)
    return 440.0 * 2 ** ((n - 69) / 12)


# (title, beats per minute, [(note or "-" for a rest, beats), ...], words that ask for it)
# Christmas songs come first: pick() takes the first match, and "jingle BELLs" must not pick Daisy Bell.
SONGS: dict[str, dict] = {
    "jinglebeeps": {
        "title": "Jingle Beeps, my own robot Christmas song", "xmas": True,
        "bpm": 150, "keys": ["jingle beep", "robot christmas", "your christmas song", "your own christmas"],
        "notes": [("G5", 0.5), ("E5", 0.5), ("G5", 0.5), ("C6", 1.5), ("-", 0.5),
                  ("A5", 0.5), ("G5", 0.5), ("E5", 0.5), ("D5", 1.5), ("-", 0.5),
                  ("F5", 0.5), ("F5", 0.5), ("A5", 0.5), ("G5", 0.5), ("E5", 0.5), ("C5", 0.5), ("D5", 1),
                  ("G5", 0.5), ("E5", 0.5), ("G5", 0.5), ("C6", 0.5), ("B5", 0.5), ("D6", 0.5), ("C6", 2)],
    },
    "jingle": {
        "title": "Jingle Bells, the first song ever played in space", "xmas": True,
        "bpm": 200, "keys": ["jingle bell", "jingle", "sleigh", "one horse open"],
        "notes": [("E5", 1), ("E5", 1), ("E5", 2), ("E5", 1), ("E5", 1), ("E5", 2),
                  ("E5", 1), ("G5", 1), ("C5", 1.5), ("D5", 0.5), ("E5", 4),
                  ("F5", 1), ("F5", 1), ("F5", 1.5), ("F5", 0.5), ("F5", 1), ("E5", 1), ("E5", 1), ("E5", 0.5), ("E5", 0.5),
                  ("E5", 1), ("D5", 1), ("D5", 1), ("E5", 1), ("D5", 2), ("G5", 2),
                  ("E5", 1), ("E5", 1), ("E5", 2), ("E5", 1), ("E5", 1), ("E5", 2),
                  ("E5", 1), ("G5", 1), ("C5", 1.5), ("D5", 0.5), ("E5", 4),
                  ("F5", 1), ("F5", 1), ("F5", 1.5), ("F5", 0.5), ("F5", 1), ("E5", 1), ("E5", 1), ("E5", 0.5), ("E5", 0.5),
                  ("G5", 1), ("G5", 1), ("F5", 1), ("D5", 1), ("C5", 4)],
    },
    "silent": {
        "title": "Silent Night", "xmas": True,
        "bpm": 160, "keys": ["silent night", "silent", "holy night"],
        "notes": [("G4", 1.5), ("A4", 0.5), ("G4", 1), ("E4", 3),
                  ("G4", 1.5), ("A4", 0.5), ("G4", 1), ("E4", 3),
                  ("D5", 2), ("D5", 1), ("B4", 3), ("C5", 2), ("C5", 1), ("G4", 3),
                  ("A4", 2), ("A4", 1), ("C5", 1.5), ("B4", 0.5), ("A4", 1), ("G4", 1.5), ("A4", 0.5), ("G4", 1), ("E4", 3),
                  ("A4", 2), ("A4", 1), ("C5", 1.5), ("B4", 0.5), ("A4", 1), ("G4", 1.5), ("A4", 0.5), ("G4", 1), ("E4", 3),
                  ("D5", 2), ("D5", 1), ("F5", 1.5), ("D5", 0.5), ("B4", 1), ("C5", 3), ("E5", 3),
                  ("C5", 1), ("G4", 1), ("E4", 1), ("G4", 1.5), ("F4", 0.5), ("D4", 1), ("C4", 6)],
    },
    "deck": {
        "title": "Deck the Halls", "xmas": True,
        "bpm": 150, "keys": ["deck the hall", "fa la la", "deck", "holly"],
        "notes": [("G5", 1.5), ("F5", 0.5), ("E5", 1), ("D5", 1), ("C5", 1), ("D5", 1), ("E5", 1), ("C5", 1),
                  ("D5", 0.5), ("E5", 0.5), ("F5", 0.5), ("D5", 0.5), ("E5", 1.5), ("D5", 0.5), ("C5", 1), ("B4", 1), ("C5", 2),
                  ("G5", 1.5), ("F5", 0.5), ("E5", 1), ("D5", 1), ("C5", 1), ("D5", 1), ("E5", 1), ("C5", 1),
                  ("D5", 0.5), ("E5", 0.5), ("F5", 0.5), ("D5", 0.5), ("E5", 1.5), ("D5", 0.5), ("C5", 1), ("B4", 1), ("C5", 2)],
    },
    "wishyou": {
        "title": "We Wish You a Merry Christmas", "xmas": True,
        "bpm": 170, "keys": ["we wish you", "wish you a merry", "figgy pudding"],
        "notes": [("G4", 1),
                  ("C5", 1), ("C5", 0.5), ("D5", 0.5), ("C5", 0.5), ("B4", 0.5), ("A4", 1), ("A4", 1),
                  ("A4", 1), ("D5", 1), ("D5", 0.5), ("E5", 0.5), ("D5", 0.5), ("C5", 0.5), ("B4", 1), ("G4", 1),
                  ("G4", 1), ("E5", 1), ("E5", 0.5), ("F5", 0.5), ("E5", 0.5), ("D5", 0.5), ("C5", 1), ("A4", 1),
                  ("G4", 0.5), ("G4", 0.5), ("A4", 1), ("D5", 1), ("B4", 1), ("C5", 3)],
    },
    "daisy": {
        "title": "Daisy Bell, the song HAL sings in 2001",
        "bpm": 160, "keys": ["daisy", "bicycle", "hal", "bell"],
        "notes": [("C5", 3), ("A4", 3), ("F4", 3), ("C4", 3),
                  ("D4", 1), ("E4", 1), ("F4", 1), ("D4", 2), ("F4", 1), ("C4", 5), ("-", 1),
                  ("G4", 3), ("C5", 3), ("A4", 3), ("F4", 3),
                  ("D4", 1), ("E4", 1), ("F4", 1), ("G4", 2), ("A4", 1), ("G4", 5)],
    },
    "sunrise": {
        "title": "the 2001 sunrise fanfare",
        "bpm": 92, "keys": ["2001", "zarathustra", "sunrise", "space odyssey", "fanfare from 2001"],
        "notes": [("C4", 2), ("G4", 2), ("C5", 2), ("E5", 0.5), ("Eb5", 3), ("-", 1),
                  ("C4", 2), ("G4", 2), ("C5", 2), ("Eb5", 0.5), ("E5", 3), ("-", 1),
                  ("C4", 2), ("G4", 2), ("C5", 2), ("E5", 0.5), ("F5", 1.5), ("G5", 1), ("A5", 1), ("B5", 1), ("C6", 4)],
    },
    "danube": {
        "title": "The Blue Danube, the space waltz",
        "bpm": 170, "keys": ["danube", "waltz", "blue"],
        "notes": [("D4", 1), ("D4", 1), ("F#4", 1), ("A4", 1), ("A4", 2), ("A5", 1), ("A5", 2), ("F#5", 1), ("F#5", 2),
                  ("D4", 1), ("D4", 1), ("F#4", 1), ("A4", 1), ("A4", 2), ("A5", 1), ("A5", 2), ("G5", 1), ("G5", 2),
                  ("C#4", 1), ("C#4", 1), ("E4", 1), ("B4", 1), ("B4", 2), ("B5", 1), ("B5", 2), ("G5", 1), ("G5", 2),
                  ("C#4", 1), ("C#4", 1), ("E4", 1), ("B4", 1), ("B4", 2), ("B5", 1), ("B5", 2), ("F#5", 1), ("F#5", 3)],
    },
    "twinkle": {
        "title": "Twinkle Twinkle Little Star",
        "bpm": 120, "keys": ["twinkle", "little star", "lullaby", "baby"],
        "notes": [("C5", 1), ("C5", 1), ("G5", 1), ("G5", 1), ("A5", 1), ("A5", 1), ("G5", 2),
                  ("F5", 1), ("F5", 1), ("E5", 1), ("E5", 1), ("D5", 1), ("D5", 1), ("C5", 2),
                  ("G5", 1), ("G5", 1), ("F5", 1), ("F5", 1), ("E5", 1), ("E5", 1), ("D5", 2),
                  ("G5", 1), ("G5", 1), ("F5", 1), ("F5", 1), ("E5", 1), ("E5", 1), ("D5", 2),
                  ("C5", 1), ("C5", 1), ("G5", 1), ("G5", 1), ("A5", 1), ("A5", 1), ("G5", 2),
                  ("F5", 1), ("F5", 1), ("E5", 1), ("E5", 1), ("D5", 1), ("D5", 1), ("C5", 2)],
    },
    "birthday": {
        "title": "Happy Birthday",
        "bpm": 110, "keys": ["birthday"],
        "notes": [("G4", 0.75), ("G4", 0.25), ("A4", 1), ("G4", 1), ("C5", 1), ("B4", 2),
                  ("G4", 0.75), ("G4", 0.25), ("A4", 1), ("G4", 1), ("D5", 1), ("C5", 2),
                  ("G4", 0.75), ("G4", 0.25), ("G5", 1), ("E5", 1), ("C5", 1), ("B4", 1), ("A4", 2),
                  ("F5", 0.75), ("F5", 0.25), ("E5", 1), ("C5", 1), ("D5", 1), ("C5", 3)],
    },
    # Max's own songs.
    "fanfare": {
        "title": "my Droid Fanfare, a heroic space song I wrote myself",
        "bpm": 132, "keys": ["fanfare", "hero", "space song", "epic", "star wars", "march", "battle", "transformers"],
        "notes": [("G4", 0.5), ("G4", 0.5), ("C5", 2), ("G5", 2), ("F5", 0.33), ("E5", 0.33), ("D5", 0.34), ("C6", 2), ("G5", 1),
                  ("F5", 0.33), ("E5", 0.33), ("D5", 0.34), ("C6", 2), ("G5", 1), ("F5", 0.33), ("E5", 0.33), ("F5", 0.34), ("D5", 2), ("-", 1),
                  ("E5", 1), ("G5", 1), ("C6", 1), ("B5", 0.5), ("A5", 0.5), ("G5", 3)],
    },
    "happy": {
        "title": "Happy Beeps, my bouncy robot song",
        "bpm": 150, "keys": ["happy", "bouncy", "robot song", "beep", "dance"],
        "notes": [("C5", 0.5), ("E5", 0.5), ("G5", 1), ("E5", 0.5), ("G5", 0.5), ("C6", 1), ("-", 0.5),
                  ("A5", 0.5), ("G5", 0.5), ("E5", 0.5), ("F5", 0.5), ("D5", 1), ("-", 0.5),
                  ("D5", 0.5), ("F5", 0.5), ("A5", 1), ("G5", 0.5), ("F5", 0.5), ("E5", 0.5), ("D5", 0.5),
                  ("C5", 0.5), ("E5", 0.5), ("G5", 0.5), ("C6", 0.5), ("G5", 0.5), ("C6", 1.5)],
    },
}


def pick(text: str) -> str:
    """Which song does this request mean? A random carol for "a Christmas song", else random."""
    t = text.lower()
    xmas = [k for k, s in SONGS.items() if s.get("xmas")]
    for key in xmas:
        if any(k in t for k in SONGS[key]["keys"]):
            return key
    if re.search(r"christmas|xmas|carol|holiday|festive|santa", t):   # "Blue Christmas" is no waltz
        return random.choice(xmas)
    for key, song in SONGS.items():
        if any(k in t for k in song["keys"]):
            return key
    return random.choice(list(SONGS))


def wants_movie_theme(text: str) -> bool:
    """Whether someone asked for a (copyrighted) movie theme Max doesn't have."""
    return bool(re.search(r"star wars|transformers|wall-?e|terminator|imperial|r2|bb-?8|movie theme", text, re.I))


def render(key: str, sr: int = 16000) -> tuple[np.ndarray, list[float]]:
    """Synthesize a song; return (audio, start time in seconds of every note) for antenna dancing."""
    song = SONGS[key]
    beat = 60.0 / song["bpm"]
    out, starts, now = [], [], 0.0
    for note, beats in song["notes"]:
        dur = beats * beat
        n = int(sr * dur)
        if note == "-":
            out.append(np.zeros(n, dtype=np.float32))
            now += dur
            continue
        starts.append(now)
        t = np.arange(n) / sr
        f0 = _freq(note)
        scoop = 1 - 0.12 * np.exp(-t / 0.025)                          # slide up into the note
        vib = 1 + 0.012 * np.sin(2 * np.pi * 6 * t) * np.clip((t - 0.15) / 0.2, 0, 1)  # wobble on long notes
        phase = 2 * np.pi * np.cumsum(f0 * scoop * vib) / sr
        tone = np.sin(phase) + 0.3 * np.sin(2 * phase) + 0.1 * np.sin(3 * phase)
        play = min(n, int(sr * max(0.06, dur - 0.035)))                # tiny gap: notes pop separately
        env = np.zeros(n)
        env[:play] = np.minimum(1, np.minimum(t[:play] / 0.008, (t[play - 1] - t[:play]) / 0.03 + 0.001))
        out.append((0.25 * env * tone).astype(np.float32))
        now += dur
    return np.concatenate(out), starts


def titles() -> str:
    """Short list of song titles, for prompts."""
    return ", ".join(s["title"].split(",")[0] for s in SONGS.values())
