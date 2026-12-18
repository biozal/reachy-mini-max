"""Naps: "Max, sleep for 30 minutes" turns his microphone off for that long.

parse_nap(text) understands what people say (Whisper usually writes numbers as digits, but
not always):
    "sleep for 30 minutes", "take a nap for an hour", "turn off your mic for half an hour",
    "stop listening for an hour and a half", "mute yourself for 2 hours",
    "sleep until 3 pm", "nap until 3:30", "sleep until noon"
It returns the nap length in seconds, 0 for a mic-off request without a time ("turn off your
mic"), or None when the text isn't a nap request (plain "go to sleep" stays the old sleep,
where he keeps listening for his name).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

NAP_MAX_S = 12 * 3600

_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
          "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
          "twenty-five": 25, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60,
          "ninety": 90, "a couple of": 2, "a couple": 2, "couple of": 2}
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted((re.escape(w) for w in _WORDS), key=len, reverse=True)) + r")"
_UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)"

# What counts as asking for a nap / mic off.
_ASK = re.compile(
    r"\b(sleep|nap|snooze|rest|mute( yourself)?|stop listening|don'?t listen|quit listening|"
    r"(turn|switch|shut) (off )?(your |the )?(mic|microphone|ears)( off)?|"
    r"(mic|microphone|ears) off)\b", re.I)
_FOR = re.compile(r"\bfor\s+(?:about\s+|like\s+)?(.+)$", re.I)
_UNTIL = re.compile(r"\buntil\s+(noon|midnight|(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?)", re.I)
_MIC = re.compile(r"\b(mic|microphone|ears|stop listening|don'?t listen|quit listening|mute)\b", re.I)


def _amount(s: str) -> float | None:
    """'30 minutes' / 'an hour and a half' / 'half an hour' / '1.5 hours' -> seconds."""
    s = s.lower().strip(" .!?,")
    if re.match(r"(a |one )?half (an |a )?hour", s):
        return 1800
    m = re.match(_NUM + r"\s+and\s+a\s+half\s+" + _UNIT, s)
    if m:                                   # "one and a half hours"
        n = float(m.group(1)) if m.group(1)[0].isdigit() else _WORDS[m.group(1)]
        return (n + 0.5) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)[0]]
    m = re.match(_NUM + r"\s*" + _UNIT + r"(\s+and\s+a\s+half)?", s)
    if not m:
        m2 = re.match(r"(an|a|one) hour and a half", s)
        return 5400 if m2 else None
    n = float(m.group(1)) if m.group(1)[0].isdigit() else _WORDS[m.group(1)]
    if m.group(3):
        n += 0.5
    unit = m.group(2)[0]
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


def _until(m: re.Match, now: datetime) -> float:
    word = m.group(1).lower()
    if word in ("noon", "midnight"):
        h, mi = (12 if word == "noon" else 0), 0
    else:
        h, mi = int(m.group(2)), int(m.group(3) or 0)
        ampm = (m.group(4) or "").replace(".", "").lower()
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
        elif not ampm and h < 12:     # "until 3": the next 3 o'clock
            t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
            if t <= now:
                h += 12
    t = now.replace(hour=h % 24, minute=mi, second=0, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    return (t - now).total_seconds()


# Only these words may come before the nap words, so it's a command to Max, not a story
# ("I didn't sleep for 3 hours" is not a nap request).
_LEAD = {"hey", "hi", "ok", "okay", "max", "maxie", "please", "can", "could", "would", "will", "you", "go",
         "to", "take", "a", "little", "quick", "short", "just", "and", "now", "why", "don't", "dont", "so",
         "alright", "all", "right", "time", "it's", "its", "for", "have", "yourself"}


def _is_command(text: str, m: re.Match) -> bool:
    before = re.findall(r"[a-z']+", text[:m.start()].lower())
    return len(before) <= 6 and all(w in _LEAD for w in before)


def parse_nap(text: str, now: datetime | None = None) -> float | None:
    m = _ASK.search(text)
    if not m or not _is_command(text, m):
        return None
    now = now or datetime.now()
    seconds = None
    if m := _UNTIL.search(text):
        seconds = _until(m, now)
    elif m := _FOR.search(text):
        seconds = _amount(m.group(1))
    if seconds is None:
        # A time-less "turn off your mic" is a nap request without a time; anything else
        # ("go to sleep", "rest your eyes") is not a nap.
        return 0 if _MIC.search(text) else None
    return max(10.0, min(NAP_MAX_S, seconds))


def say_length(seconds: float) -> str:
    """1800 -> 'thirty minutes'-ish text for Max to say ('30 minutes', '1 hour and 30 minutes')."""
    if seconds < 60:
        return f"{round(seconds)} seconds"
    m = round(seconds / 60)
    h, m = divmod(m, 60)
    parts = ([f"{h} hour{'s' if h != 1 else ''}"] if h else []) + ([f"{m} minute{'s' if m != 1 else ''}"] if m else [])
    return " and ".join(parts) or "a minute"
