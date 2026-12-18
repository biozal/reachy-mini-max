"""Teach Max a body of documentation (product docs, a repo's markdown, a folder of notes).

    # A docs site that publishes an llms.txt index (Mintlify, GitBook and many others do):
    .venv/bin/python scripts/ingest_docs.py add acme-docs --llms-txt https://docs.acme.com/llms.txt
    # Markdown files in a git repository (globs relative to the repo root):
    .venv/bin/python scripts/ingest_docs.py add acme-skills --git https://github.com/acme/skills.git --include "skills/**/*.md"
    # A local folder:
    .venv/bin/python scripts/ingest_docs.py add my-notes --dir ~/Notes --include "**/*.md"

    .venv/bin/python scripts/ingest_docs.py refresh          # re-fetch every source (or: refresh acme-docs)
    .venv/bin/python scripts/ingest_docs.py list
    .venv/bin/python scripts/ingest_docs.py remove acme-docs

Each source is split into sections of about 1,500 characters, saved as
knowledge/local/docs-<name>.jsonl (git-ignored, and included in backups) and loaded into the
memory database. The list of sources is knowledge/local/sources.json, so `refresh` can pull
fresh copies later. Max finds relevant sections automatically and can search them with his
search_docs tool ("Max, how does Acme handle sync conflicts?").
"""
import argparse
import fnmatch
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from max import config  # noqa: E402
from max.memory import Memory  # noqa: E402

LOCAL = config.KNOWLEDGE_DIR / "local"
SOURCES = LOCAL / "sources.json"
CHUNK = 1500          # target characters per section
HARD_MAX = 2400       # never embed more than this (the embedding model's context is limited)


# --- markdown → sections ------------------------------------------------------------------
_JSX_LINE = re.compile(r"^\s*</?[A-Z][\w.]*(\s[^>]*)?/?>\s*$")       # <Tabs>, </Note>, <Card ... />
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


def clean(md: str) -> str:
    """Drop front matter, JSX/MDX component tags, images and link targets; squeeze blank lines."""
    md = _FRONTMATTER.sub("", md)
    lines = [ln for ln in md.splitlines() if not _JSX_LINE.match(ln)]
    md = _LINK.sub(r"\1", _IMAGE.sub("", "\n".join(lines)))
    return re.sub(r"\n{3,}", "\n\n", md).strip()


def split_sections(md: str) -> list[tuple[str, str]]:
    """[(heading path, text)] split at #, ## and ### headings (not inside code blocks)."""
    out, path, buf, in_code = [], [], [], False
    for line in md.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        m = None if in_code else re.match(r"^(#{1,3})\s+(.*)", line)
        if m:
            if "".join(buf).strip():
                out.append((" > ".join(path), "\n".join(buf).strip()))
            level = len(m.group(1))
            path = path[:level - 1] + [m.group(2).strip()]
            buf = []
        else:
            buf.append(line)
    if "".join(buf).strip():
        out.append((" > ".join(path), "\n".join(buf).strip()))
    return out


def pack_chunks(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Merge small sections and split big ones (at paragraph breaks) to about CHUNK characters."""
    chunks: list[tuple[str, str]] = []
    for heading, text in sections:
        paras, cur = text.split("\n\n"), ""
        for p in paras:
            if len(p) > HARD_MAX:                                  # e.g. a huge code block
                p = p[:HARD_MAX - 20] + "\n…(truncated)"
            if cur and len(cur) + len(p) > CHUNK:
                chunks.append((heading, cur.strip()))
                cur = ""
            cur += p + "\n\n"
        if cur.strip():
            if chunks and chunks[-1][0] == heading and len(chunks[-1][1]) + len(cur) < CHUNK:
                chunks[-1] = (heading, chunks[-1][1] + "\n\n" + cur.strip())
            elif chunks and len(chunks[-1][1]) + len(cur) < CHUNK // 2:   # tiny section: join previous
                chunks[-1] = (chunks[-1][0], chunks[-1][1] + f"\n\n{heading}:\n" + cur.strip())
            else:
                chunks.append((heading, cur.strip()))
    return chunks


def doc_entries(name: str, page_title: str, source: str, md: str) -> list[dict]:
    """Sections of one page as JSONL entries."""
    slug = re.sub(r"[^a-z0-9]+", "-", source.lower()).strip("-")[-80:]
    out = []
    for i, (heading, text) in enumerate(pack_chunks(split_sections(clean(md)))):
        if len(text) < 80:
            continue
        title = page_title if not heading or heading == page_title else f"{page_title} > {heading}"
        out.append({"id": f"{slug}-{i}", "title": title[:200], "source": source, "text": text[:HARD_MAX]})
    return out


# --- sources ------------------------------------------------------------------------------
def fetch_llms_txt(name: str, url: str) -> list[dict]:
    """Every page listed in an llms.txt index, fetched as markdown."""
    index = httpx.get(url, timeout=30, follow_redirects=True).text
    pages = re.findall(r"^\s*-\s*\[([^\]]+)\]\((https?://[^)\s]+)\)", index, re.M)
    print(f"  {len(pages)} pages in {url}")

    def get(page):
        title, link = page
        for attempt in range(3):
            try:
                r = httpx.get(link, timeout=60, follow_redirects=True)
                r.raise_for_status()
                return doc_entries(name, title, link.removesuffix(".md"), r.text)
            except httpx.HTTPStatusError as e:          # 404 etc.: retrying won't help
                print(f"  ⚠ {link}: HTTP {e.response.status_code}")
                return []
            except Exception as e:
                if attempt == 2:
                    print(f"  ⚠ {link}: {e}")
        return []
    with ThreadPoolExecutor(6) as pool:
        return [e for page in pool.map(get, pages) for e in page]


def read_files(name: str, root: Path, includes: list[str], base_url: str = "") -> list[dict]:
    """Markdown files under root that match any include glob."""
    files = sorted(p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts
                   and any(fnmatch.fnmatch(str(p.relative_to(root)), g) for g in includes))
    print(f"  {len(files)} files")
    out = []
    for p in files:
        rel = str(p.relative_to(root))
        md = p.read_text(errors="replace")
        m = re.search(r"^#\s+(.+)", md, re.M)
        fm = re.search(r"^name:\s*(.+)$", md[:500], re.M)            # SKILL.md front matter
        title = (fm.group(1).strip() if fm else None) or (m.group(1).strip() if m else rel)
        title = f"{title} ({rel})" if fm or not m else title
        out += doc_entries(name, title, f"{base_url}/{rel}" if base_url else rel, md)
    return out


def fetch(src: dict) -> list[dict]:
    name = src["name"]
    if src["type"] == "llms-txt":
        return fetch_llms_txt(name, src["url"])
    if src["type"] == "git":
        with tempfile.TemporaryDirectory() as tmp:
            # "--": a URL can never be taken as a git option
            subprocess.run(["git", "clone", "-q", "--depth", "1", "--", src["url"], tmp], check=True)
            web = src["url"].removesuffix(".git")
            base = f"{web}/blob/HEAD" if urlparse(web).hostname == "github.com" else web
            return read_files(name, Path(tmp), src["include"], base)
    if src["type"] == "dir":
        return read_files(name, Path(src["path"]).expanduser(), src["include"])
    raise ValueError(f"unknown source type {src['type']}")


def load_sources() -> list[dict]:
    return json.loads(SOURCES.read_text()) if SOURCES.exists() else []


def save_sources(sources: list[dict]) -> None:
    LOCAL.mkdir(parents=True, exist_ok=True)
    SOURCES.write_text(json.dumps(sources, indent=2) + "\n")


def ingest(src: dict, mem: Memory) -> None:
    print(f"→ {src['name']} ({src['type']})")
    entries = fetch(src)
    seen, unique = set(), []
    for e in entries:                       # ids must be unique within the file
        while e["id"] in seen:
            e["id"] += "-x"
        seen.add(e["id"])
        unique.append(e)
    path = LOCAL / f"docs-{src['name']}.jsonl"
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in unique))
    print(f"  {len(unique)} sections, {sum(len(e['text']) for e in unique) / 1e6:.1f} MB → {path.relative_to(ROOT)}")
    stats = mem.load_knowledge_file(path, "doc")
    print("  database: " + ", ".join(f"{v} {k}" for k, v in stats.items()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="add a source and ingest it")
    a.add_argument("name", help="short name, e.g. acme-docs")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--llms-txt", metavar="URL")
    g.add_argument("--git", metavar="URL")
    g.add_argument("--dir", metavar="PATH")
    a.add_argument("--include", action="append", help="glob of files to read (repeatable; default **/*.md)")
    a.add_argument("--description", default="", help="what this is, shown to Max (e.g. 'Acme product docs')")
    r = sub.add_parser("refresh", help="re-fetch sources")
    r.add_argument("name", nargs="?")
    d = sub.add_parser("remove", help="forget a source")
    d.add_argument("name")
    sub.add_parser("list", help="list sources")
    args = ap.parse_args()

    sources = load_sources()
    if args.cmd == "list":
        for s in sources:
            f = LOCAL / f"docs-{s['name']}.jsonl"
            n = sum(1 for _ in f.open()) if f.exists() else 0
            print(f"  {s['name']:20} {s['type']:9} {n:5} sections  {s.get('url') or s.get('path')}")
        return
    mem = Memory()
    if args.cmd == "remove":
        save_sources([s for s in sources if s["name"] != args.name])
        (LOCAL / f"docs-{args.name}.jsonl").unlink(missing_ok=True)
        mem.load_knowledge()          # drops the pack from the database
        print(f"✓ removed {args.name}")
        return
    if args.cmd == "add":
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.name):
            sys.exit("name: lowercase letters, digits, - and _ only")
        src = {"name": args.name, "description": args.description}
        if args.llms_txt:
            src.update(type="llms-txt", url=args.llms_txt)
        elif args.git:
            src.update(type="git", url=args.git, include=args.include or ["**/*.md"])
        else:
            src.update(type="dir", path=args.dir, include=args.include or ["**/*.md"])
        sources = [s for s in sources if s["name"] != args.name] + [src]
        save_sources(sources)
        ingest(src, mem)
        return
    todo = [s for s in sources if not args.name or s["name"] == args.name]
    if not todo:
        sys.exit("no such source; see list")
    for s in todo:
        ingest(s, mem)


if __name__ == "__main__":
    main()
