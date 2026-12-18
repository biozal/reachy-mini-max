"""Who Max works for: copy this file to max/profile.py and fill it in.

max/profile.py is listed in .gitignore, so your personal details never end up in git.
If it doesn't exist, Max runs with these placeholder values.
"""

OWNER = "Alex"

# People Max may hear named; helps the speech recogniser (Whisper) spell them right.
KNOWN_NAMES = ["Alex", "Sam"]

# True facts about you and your household that Max may share (one bullet per line).
# Keep it short: it goes into every prompt.
ABOUT_OWNER = """\
- Your owner is Alex. They live in Springfield with their partner Sam and a dog called Biscuit.
- Alex is a big fan of the Springfield Isotopes: cheer with them, be excited about wins, \
sympathetic about losses.
- You run entirely on Alex's Mac, connected to your body by USB."""

# Weather "at home" (when someone asks about the weather without naming a place).
HOME_LOCATION = "Springfield, Illinois"
HOME_ZIP = ""                      # optional US ZIP code: more precise than the town name
TEMPERATURE_UNIT = "fahrenheit"    # or "celsius"

# Teams Max follows, from ESPN's public API. Team ids for a league are listed at e.g.
# https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams. Leave empty for none.
FAVORITE_TEAMS = {
    # "packers": {"name": "Green Bay Packers", "league": "nfl", "id": "9", "aliases": ["packers", "green bay"]},
}
