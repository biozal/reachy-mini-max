"""Teach Max about you: a typed interview whose answers become facts in his memory.

    .venv/bin/python scripts/interview.py                 # interview the owner (OWNER in max/profile.py)
    .venv/bin/python scripts/interview.py --name Sam      # interview someone else in the household
    .venv/bin/python scripts/interview.py --section music # just one section
    .venv/bin/python scripts/interview.py --list          # sections and progress
    .venv/bin/python scripts/interview.py --redo          # ask everything again

Questions come from knowledge/interview.json (edit it freely). Press Enter to skip a question,
type 'quit' to stop: progress is saved and the next run picks up where you left off. Each
answer is turned into short facts by the local model, which may ask one follow-up question.
Facts go into data/max.db (source 'interview'); see them with scripts/init_memory.py --list.
Max can be running at the same time.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openai import OpenAI  # noqa: E402

from max import config  # noqa: E402
from max.learning import _parse  # noqa: E402
from max.memory import Memory  # noqa: E402

SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {"type": "array", "items": {"type": "string"}},
        "follow_up": {"type": "string"},
    },
    "required": ["facts", "follow_up"],
}

RULES = """\
You help a desk robot named Max get to know {name}. Turn {name}'s answer into facts for Max's \
long-term memory, and optionally ask one follow-up question.

facts: short, self-contained third-person sentences that name {name}, one idea each, keeping \
the details and the wording that matters (titles, names, dates, reasons). e.g. "{name}'s \
favorite movie is Aliens, mostly for Ripley." Preferences about how Max should behave become \
instructions to Max, e.g. "{name} wants Max to never joke about his weight." Nothing invented, \
nothing the answer doesn't say. If the answer has no real information, return no facts.
follow_up: one short, curious, friendly question that would teach Max something worth \
remembering, ONLY if the answer clearly invites it (a story hinted at, a list without reasons). \
Otherwise an empty string. Never ask what was already answered."""


def ask(prompt: str) -> str | None:
    try:
        return input(prompt).strip()
    except EOFError:
        return None


def extract(client: OpenAI, name: str, question: str, answer: str, follow: bool) -> tuple[list[str], str]:
    r = client.chat.completions.create(
        model=config.LLM_MODEL, temperature=0.2, max_tokens=600, reasoning_effort=config.LLM_REASONING,
        response_format={"type": "json_schema", "json_schema": {"name": "interview", "strict": True, "schema": SCHEMA}},
        messages=[{"role": "system", "content": RULES.format(name=name)},
                  {"role": "user", "content": f"Question: {question}\n{name}'s answer: {answer}"
                   + ("" if follow else "\n(No follow-up this time: return an empty follow_up.)")}])
    out = _parse(r.choices[0].message.content)
    return [f for f in out.get("facts", []) if f.strip()], (out.get("follow_up", "").strip() if follow else "")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default=config.OWNER, help="who is being interviewed (default: the owner)")
    ap.add_argument("--section", help="only this section id")
    ap.add_argument("--redo", action="store_true", help="ask already-answered questions again")
    ap.add_argument("--list", action="store_true", help="list sections and progress")
    ap.add_argument("--no-follow-up", action="store_true", help="never ask follow-up questions")
    args = ap.parse_args()

    bank = json.loads((config.KNOWLEDGE_DIR / "interview.json").read_text())
    mem = Memory()
    key = f"interview_done:{args.name.lower()}"
    row = mem.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    done = set(json.loads(row[0])) if row else set()

    def save_progress():
        with mem.db:
            mem.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(sorted(done))))

    if args.list:
        for sec in bank["sections"]:
            ids = [q["id"] for q in sec["questions"]]
            print(f"  {sec['id']:10} {sec['title']:28} {sum(i in done for i in ids)}/{len(ids)} answered")
        return

    sections = [s for s in bank["sections"] if not args.section or s["id"] == args.section]
    if not sections:
        sys.exit(f"No section {args.section!r}; see --list")
    todo = [(s, q) for s in sections for q in s["questions"] if args.redo or q["id"] not in done]
    if not todo:
        print(f"All done for {args.name}! (--redo to go again, --list for sections)")
        return

    client = OpenAI(base_url=config.LLM_BASE_URL, api_key="lm-studio", timeout=120)
    print(f"🤖 Hi {args.name}! Let's teach Max about you. {len(todo)} questions to go.")
    print("   Enter = skip, 'quit' = stop (progress is saved).\n")
    current = None
    total = 0
    for sec, q in todo:
        if sec is not current:
            current = sec
            print(f"── {sec['title']} ──")
        answer = ask(f"❓ {q['q']}\n> ")
        if answer is None or answer.lower() in ("quit", "exit", "q"):
            break
        if not answer:
            print()
            continue
        question, follow = q["q"], not args.no_follow_up
        while True:
            try:
                facts, follow_up = extract(client, args.name, question, answer, follow)
            except Exception as e:
                print(f"   ⚠ couldn't reach the model ({e}); answer not saved, try again later.")
                save_progress()
                sys.exit(1)
            for f in facts:
                r = mem.remember(f, about=args.name, source="interview", pinned=bool(q.get("pin")))
                mark = {"added": "+", "updated": "~", "unchanged": "="}[r["action"]]
                print(f"   🧠 {mark} {f}")
            total += len(facts)
            if not follow_up:
                break
            more = ask(f"   ↪ {follow_up}\n> ")
            if not more or more.lower() in ("quit", "exit", "q"):
                break
            question, answer, follow = follow_up, more, False
        done.add(q["id"])
        save_progress()
        print()
    save_progress()
    print(f"✓ Saved {total} facts about {args.name}. Max uses them right away; no restart needed.")


if __name__ == "__main__":
    main()
