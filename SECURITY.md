# Security

Max runs entirely on your own computer: the models are local, and his memory, face and voice
prints live in `data/`, which is never committed. The internet is used only for the lookups he
is asked for (weather, sports, news, web pages).

## Reporting a vulnerability

Please report security problems privately through GitHub: **Security → Report a vulnerability**
on this repository. Don't open a public issue. You'll get a reply as soon as possible.

## What's in place

- Dependabot alerts and security-update pull requests; weekly version-update checks for Python
  packages and GitHub Actions (`.github/dependabot.yml`).
- `pip-audit` on every push, pull request and weekly (`.github/workflows/dependency-audit.yml`).
- CodeQL code scanning (GitHub default setup) for Python and the workflows.
- Secret scanning with push protection. Personal data and keys (`max/profile.py`,
  `.hermes_api_key`, `data/`, `models/`, `knowledge/local/`) are git-ignored.
- Workflow actions are pinned to full commit hashes and run with read-only permissions.
