"""Nap requests: durations, clock times, and not mistaking stories for commands."""
from datetime import datetime

import pytest

from max.naptime import parse_nap, say_length

NOW = datetime(2026, 12, 18, 14, 10)


@pytest.mark.parametrize("text,seconds", [
    ("Max, go to sleep for 5 minutes.", 300),
    ("Max, sleep for 30 minutes", 1800),
    ("Hey Max, take a nap for an hour.", 3600),
    ("Max, turn off your mic for half an hour", 1800),
    ("Max, stop listening for an hour and a half.", 5400),
    ("Max, mute yourself for 2 hours", 7200),
    ("Max, can you go to sleep for ten minutes?", 600),
    ("Max, sleep for one and a half hours", 5400),
    ("Max, sleep until 3 pm.", 50 * 60),
    ("Max, nap until 3:30", 80 * 60),
    ("Max, sleep until noon", 12 * 3600),         # tomorrow noon is 22 h away: capped at 12 h
    ("Max, sleep until 11:30 pm", (9 * 60 + 20) * 60),
    ("Max, sleep for 30 seconds", 30),
    ("Max, sleep for 3 seconds", 10),             # at least 10 seconds
    ("Max, sleep for 3 days", 12 * 3600),         # at most 12 hours
])
def test_naps(text, seconds):
    assert parse_nap(text, NOW) == pytest.approx(seconds)


@pytest.mark.parametrize("text", ["Max, go to sleep.", "Goodnight Max", "I didn't sleep for 3 hours last night.",
                                  "Max, what should I do for the rest of the day?", "My kid naps for an hour every day.",
                                  "Max, what's the weather for 5 days?"])
def test_not_naps(text):
    assert parse_nap(text, NOW) is None


def test_mic_off_without_time_asks():
    assert parse_nap("Max, turn off your microphone", NOW) == 0


def test_say_length():
    assert say_length(300) == "5 minutes"
    assert say_length(30) == "30 seconds"
    assert say_length(5400) == "1 hour and 30 minutes"
