"""Validate knowledge pack and style files (format: knowledge/README.md).

    .venv/bin/python scripts/check_packs.py knowledge/packs/*.jsonl knowledge/style.jsonl

Prints every problem with its file and line, and a summary; exits 1 if there were errors.
"""
import json
import re
import sys
from pathlib import Path

KINDS = {"movie", "tv", "game", "book", "comic", "song", "album", "artist", "character", "meme", "other"}
THEMES = {"robots", "ai", "time travel", "space", "sci-fi", "action", "superheroes", "star wars", "marvel",
          "video games", "music", "80s", "90s", "70s", "comedy", "rock", "pop", "metal", "grunge", "blues",
          "jazz", "prog", "synth", "christmas"}
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def check_card(c: dict) -> list[str]:
    errs = []
    for f in ("id", "title", "kind", "themes", "about", "max_take", "use_when"):
        if not c.get(f):
            errs.append(f"missing {f}")
    if c.get("id") and not ID_RE.match(c["id"]):
        errs.append(f"bad id {c['id']!r} (lowercase-slug)")
    if c.get("kind") and c["kind"] not in KINDS:
        errs.append(f"unknown kind {c['kind']!r}")
    bad = [t for t in c.get("themes", []) if t not in THEMES]
    if bad:
        errs.append(f"unknown themes {bad}")
    q = c.get("quotes", [])
    if len(q) > 4:
        errs.append(f"{len(q)} quotes (max 4)")
    errs += [f"quote too long ({len(x.split())} words): {x[:40]!r}" for x in q if len(x.split()) > 15]
    if c.get("kind") == "song" and q:
        errs.append("songs must not have quotes (no lyrics)")
    if "year" in c and c["year"] is not None and not isinstance(c["year"], int):
        errs.append("year must be an integer")
    extra = set(c) - {"id", "title", "year", "kind", "themes", "about", "characters", "quotes", "max_take", "use_when"}
    if extra:
        errs.append(f"unknown fields {sorted(extra)}")
    return errs


def check_style(c: dict) -> list[str]:
    errs = [f"missing {f}" for f in ("user", "max") if not c.get(f)]
    if set(c) - {"user", "max", "tags"}:
        errs.append(f"unknown fields {sorted(set(c) - {'user', 'max', 'tags'})}")
    return errs


def main() -> None:
    total = errors = 0
    seen: dict[str, str] = {}
    for name in sys.argv[1:]:
        path = Path(name)
        style = path.name.startswith("style")
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            total += 1
            try:
                c = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"{path}:{n}: invalid JSON: {e}")
                errors += 1
                continue
            errs = check_style(c) if style else check_card(c)
            if not style and c.get("id"):
                if c["id"] in seen:
                    errs.append(f"duplicate id (also in {seen[c['id']]})")
                seen[c["id"]] = f"{path.name}:{n}"
            for e in errs:
                print(f"{path}:{n}: {e}")
            errors += bool(errs)
    print(f"{total} entries, {errors} with problems")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
