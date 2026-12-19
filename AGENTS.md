# Agent guide: Max on the Reachy Mini

Instructions for coding agents (Codex, Claude Code, Cursor, Gemini CLI, and others) working in
this repository. Max is a fully local voice assistant for a Reachy Mini Lite robot, running on a
Mac: microphone → Whisper → a local LLM in LM Studio → Kokoro speech on the robot's speaker, with
face and voice recognition and a long-term memory. See [README.md](README.md) for the user-level
picture.

## Skills

Detailed, task-focused guides live in [`.agents/skills/`](.agents/skills/), one folder per
skill with a `SKILL.md` (the open Agent Skills format: `name` and `description` frontmatter,
then instructions). Agents that support skills load them on their own; otherwise read the one
that matches the task before changing code. Start with **max-overview**.

| Skill | Read it when |
|---|---|
| [max-overview](.agents/skills/max-overview/SKILL.md) | First: the pipeline, every module, where data lives |
| [max-run-and-test](.agents/skills/max-run-and-test/SKILL.md) | Starting/stopping Max, logs, tests, live tests, Max Monitor |
| [max-brain-and-speed](.agents/skills/max-brain-and-speed/SKILL.md) | Prompts, tools, reply speed, the LM Studio cache |
| [max-memory](.agents/skills/max-memory/SKILL.md) | Facts, learning, recall, the interview, get-to-know questions |
| [max-recognition](.agents/skills/max-recognition/SKILL.md) | Following people, face and voice recognition |
| [max-personality](.agents/skills/max-personality/SKILL.md) | How Max talks: persona, tone, style examples, packs, songs |
| [max-body-and-hardware](.agents/skills/max-body-and-hardware/SKILL.md) | Motors, camera, mic, naps, the daemon, audio routing |
| [max-privacy-and-release](.agents/skills/max-privacy-and-release/SKILL.md) | Before any commit or push, or edits to public files |

`.claude/skills` is a link to `.agents/skills`, so all agents read the same files. Edit them
in `.agents/skills/` only.

## Rules that always apply

- **Never run two copies of Max.** Check `pgrep -f "^python -m max\.main"` (keep the `^`
  anchor) before starting; stop and restart only as described in max-run-and-test. When the
  owner says "stop Max", also stop any restart you have in progress.
- **This repo is public.** Personal information stays in git-ignored places (`max/profile.py`,
  `data/`, `knowledge/local/`, `models/`, `.hermes_api_key`). Scan staged changes before every
  commit, commit with the repo's GitHub noreply identity, and **ask the owner before every
  push** (one approval doesn't cover the next). Details in max-privacy-and-release.
- **Audio plays only on the robot's speaker**, never the Mac's.
- **Everything runs locally.** No paid API keys; the internet only for lookups the owner asked
  for. Codex is used by Max only when the owner says "Codex".
- **Never put made-up test facts into Max's (or Hermes') memory.**
- **Tell the owner through Max before a live test** that needs them in front of the robot, and
  wait until they're ready.

## Commands

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests   # tests (no robot or LM Studio needed)
./run_max.sh                                              # start Max (check pgrep first)
scripts/nap_max.sh 5 / scripts/wake_max.sh                # nap (mic + camera off) / wake
apps/MaxMonitor/build_app.sh --install                    # diagnostics app
```

Python 3.12 in `.venv`; pinned dependencies in `requirements.txt`. Keep changes small and
match the surrounding style; run the tests after every change.
