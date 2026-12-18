"""See and correct what Max knows (facts and the conversation log in data/max.db).

    .venv/bin/python scripts/manage_memory.py stats
    .venv/bin/python scripts/manage_memory.py facts [--source learned]   # list facts
    .venv/bin/python scripts/manage_memory.py search "Sam birthday"       # by meaning
    .venv/bin/python scripts/manage_memory.py add "Sam's birthday is May 3rd." [--pin]
    .venv/bin/python scripts/manage_memory.py edit 12 "Sam's birthday is May 4th."
    .venv/bin/python scripts/manage_memory.py delete 12 [13 ...]
    .venv/bin/python scripts/manage_memory.py pin 12 | unpin 12           # always in his prompt, or not
    .venv/bin/python scripts/manage_memory.py log [--days 1]              # recent conversations
    .venv/bin/python scripts/manage_memory.py forget-log [--all | --days 7]  # delete conversation history

Safe while Max is running; changes apply to his next answer (pinned facts too).
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from max.memory import Memory  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats")
    f = sub.add_parser("facts")
    f.add_argument("--source", help="profile | hermes | interview | learned | told")
    s = sub.add_parser("search")
    s.add_argument("query")
    a = sub.add_parser("add")
    a.add_argument("text")
    a.add_argument("--pin", action="store_true")
    e = sub.add_parser("edit")
    e.add_argument("id", type=int)
    e.add_argument("text")
    d = sub.add_parser("delete")
    d.add_argument("ids", type=int, nargs="+")
    for name in ("pin", "unpin"):
        sub.add_parser(name).add_argument("id", type=int)
    lg = sub.add_parser("log")
    lg.add_argument("--days", type=float, default=1)
    fl = sub.add_parser("forget-log")
    g = fl.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true")
    g.add_argument("--days", type=float, help="delete only the last N days")
    args = ap.parse_args()

    mem = Memory()
    db = mem.db
    if args.cmd == "stats":
        for k, v in mem.count().items():
            print(f"  {k:14} {v}")
        for src, n in db.execute("SELECT source, count(*) FROM facts GROUP BY source"):
            print(f"  facts from {src}: {n}")
        print(f"  database: {mem.path} ({mem.path.stat().st_size / 1e6:.1f} MB)")
    elif args.cmd == "facts":
        sql, params = "SELECT id, text, source, pinned, updated FROM facts", ()
        if args.source:
            sql, params = sql + " WHERE source = ?", (args.source,)
        for fid, text, src, pinned, upd in db.execute(sql + " ORDER BY id", params):
            print(f"  {fid:4} {'📌' if pinned else '  '} [{src}, {time.strftime('%Y-%m-%d', time.localtime(upd))}] {text}")
    elif args.cmd == "search":
        for h in mem.search(args.query, k=10, min_sim=0.4, include_pinned=True):
            print(f"  {h['id']:4} {h['sim']:.2f} {'📌' if h['pinned'] else '  '} {h['text']}")
        for line in mem.search_conversations(args.query, k=5):
            print(f"  💬 {line}")
    elif args.cmd == "add":
        print(mem.remember(args.text, source="told", pinned=args.pin))
    elif args.cmd == "edit":
        mem.update(args.id, args.text)
        print(f"✓ fact {args.id} updated")
    elif args.cmd == "delete":
        for fid in args.ids:
            gone = mem.delete(fid)
            print(f"✓ deleted {fid}: {gone}" if gone else f"  no fact {fid}")
    elif args.cmd in ("pin", "unpin"):
        with db:
            db.execute("UPDATE facts SET pinned = ? WHERE id = ?", (int(args.cmd == "pin"), args.id))
        print(f"✓ fact {args.id} {args.cmd}ned")
    elif args.cmd == "log":
        for line in mem.conversations_between(time.time() - args.days * 86400, time.time() + 1, limit=500):
            print(f"  {line}")
    elif args.cmd == "forget-log":
        since = 0 if args.all else time.time() - args.days * 86400
        with mem._lock, db:
            ids = [i for (i,) in db.execute("SELECT id FROM conversations WHERE ts >= ?", (since,))]
            db.executemany("DELETE FROM conversation_vectors WHERE rowid = ?", [(i,) for i in ids])
            db.execute("DELETE FROM conversations WHERE ts >= ?", (since,))
        print(f"✓ deleted {len(ids)} logged exchanges")


if __name__ == "__main__":
    main()
