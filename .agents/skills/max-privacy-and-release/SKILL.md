---
name: max-privacy-and-release
description: Rules for keeping the owner's personal information out of this public repository, how to commit and push (privacy scan, noreply identity, ask before pushing), and the security setup (Dependabot, pip-audit, CodeQL, secret scanning). Use before any commit, push, or change to public files such as persona.md, style.jsonl, packs or docs.
---

# Privacy and releasing

This repository is **public**. Max holds a lot of personal information, and none of it may reach
git.

## Where personal information belongs

| Private (git-ignored) | Public (committed) |
|---|---|
| `max/profile.py` (owner's name, family, home town, teams) | `max/profile_example.py` (made-up "Alex"/"Sam") |
| `data/` (max.db: facts, conversation log, prints; reminders; backups) | code, tests, scripts |
| `knowledge/local/` (private persona, packs, ingested docs) | `knowledge/persona.md`, `style.jsonl`, `packs/`, questions |
| `.hermes_api_key`, `models/` | `SECURITY.md`, workflows |

Facts about the owner's life (family, health, work, where they live, their routine) go in the
database (`scripts/manage_memory.py add --pin "…"`) or `knowledge/local/`, never in public files.
Public examples use generic names ("Sam", "my human"). Product or company names from the
owner's job don't belong in public examples either.

## Before every commit

1. `git add` the intended files, then scan what's staged:
   `git diff --cached | grep -E "^\+" | grep -inE "<the owner's private words>"`, with the
   names, places, employer and email that appear in `max/profile.py` and the database. Read
   any hit.
2. Check no private file is tracked: `git ls-files | grep -E "profile.py$|\.hermes_api_key|^data/|^models/|knowledge/local"`.
3. Commit with the repo-local identity (a GitHub noreply address); never the owner's personal
   email. End messages with the co-author line the session asks for.
4. If private text slipped into an **unpushed** commit, rewrite that history before pushing.

## Pushing

Ask the owner before every push; approval for one push doesn't cover the next. Scan
`git diff origin/main..HEAD` the same way first.

## Security setup

- Dependabot alerts and security-update PRs (repo settings) and weekly version checks
  (`.github/dependabot.yml`; `reachy-mini` routine bumps ignored because it's pinned).
- `.github/workflows/dependency-audit.yml`: `pip-audit --no-deps --disable-pip -r
  requirements-dev.txt` on push, PR and weekly (several packages are macOS-only, so pins are
  audited without installing).
- CodeQL default setup (extended queries) for Python and GitHub Actions.
- Secret scanning with push protection; private vulnerability reporting (`SECURITY.md`).
- Workflow actions are pinned to full commit SHAs with read-only `permissions`. When adding a
  workflow, do the same (`gh api repos/<owner>/<action>/commits/<tag> --jq .sha`).
- New dependencies: pin an exact version in `requirements.txt` and run pip-audit locally.

## Other standing rules

- Audio plays only on the robot speaker. Models stay local; the internet is only for lookups
  the user asked for. No paid API keys by default; Codex only when the user says "Codex".
- Never seed Max's or Hermes' memory with made-up test facts.
