#!/bin/zsh
# Start Max. Uses an already-running robot daemon (e.g. from the Control app) if there is one,
# otherwise starts our own and stops it again when Max exits.
cd "$(dirname "$0")"
source .venv/bin/activate

# Two Maxes at once fight over the motors (he shakes), the camera and the mic. Never start a second.
if pgrep -f "^python -m max\.main" >/dev/null; then
  echo "Max is already running (pid $(pgrep -f '^python -m max\.main' | tr '\n' ' ')). Stop him first." >&2
  exit 1
fi

if ! curl -s -m 1 http://localhost:1234/v1/models >/dev/null; then
  echo "Starting LM Studio server…"
  ~/.lmstudio/bin/lms server start >/dev/null 2>&1
fi

# Both brains loaded with a 64k context: fast (26B) for chat, smart (31B) for Hermes.
LMS=~/.lmstudio/bin/lms
for M in google/gemma-4-26b-a4b-qat google/gemma-4-31b-qat; do
  if ! $LMS ps 2>/dev/null | grep -q "^$M "; then
    echo "Loading $M…"
    $LMS load "$M" --context-length 65536 --identifier "$M" -y >/dev/null 2>&1
  fi
done

# Embedding model for Max's long-term memory search (small; see max/memory.py).
EMBED=text-embedding-nomic-embed-text-v1.5
if ! $LMS ps 2>/dev/null | grep -q "^$EMBED "; then
  echo "Loading $EMBED…"
  $LMS load "$EMBED" --identifier "$EMBED" -y >/dev/null 2>&1
fi

# Hermes deep brain (local) and Codex agent. They keep running after Max exits.
HERMES=~/.local/bin/hermes
if [ -x $HERMES ]; then
  if ! curl -s -m 1 http://127.0.0.1:8642/health >/dev/null; then
    echo "Starting Hermes (local deep brain)…"
    nohup $HERMES gateway run > /tmp/hermes_gateway.log 2>&1 &   # serves both agents (local + codex)
  fi
fi

# The Reachy Mini Control app force-kills any robot daemon it didn't start ("Cleaning up
# existing daemons…" = pkill -9), which leaves Max deaf to his body. Close it first.
if pgrep -xq reachy-mini-control; then
  echo "Closing the Reachy Mini Control app (it would kill Max's robot daemon)…"
  osascript -e 'quit app "Reachy Mini Control"' 2>/dev/null
  for i in {1..20}; do pgrep -xq reachy-mini-control || break; sleep 0.5; done
  pkill -x reachy-mini-control 2>/dev/null
  sleep 1
fi

OWN_DAEMON=""
if ! curl -s -m 1 http://localhost:8000/api/daemon/status >/dev/null; then
  echo "Starting robot daemon…"
  reachy-mini-daemon > /tmp/max_daemon.log 2>&1 &
  OWN_DAEMON=$!
  trap 'echo "Stopping robot daemon…"; kill -INT $OWN_DAEMON 2>/dev/null; wait $OWN_DAEMON 2>/dev/null' EXIT
  for i in {1..40}; do
    curl -s -m 1 http://localhost:8000/api/daemon/status >/dev/null && break
    sleep 0.5
  done
fi

# Fully offline: never contact Hugging Face once models are downloaded.
export HF_HUB_OFFLINE=1

# Keep Max running. A normal stop (Ctrl-C, or `pkill -INT` → exit 0) ends the loop; anything
# else (a crash, being killed, or exit 75 when his mic stalled and he needs a fresh start)
# starts him again. Gives up after 5 restarts in 10 minutes so a broken setup can't loop.
# Every exit is noted in data/max_exits.log.
mkdir -p data
STOPPING=""
trap 'STOPPING=1' INT TERM
RESTARTS=()
while true; do
  python -m max.main
  CODE=$?
  echo "$(date '+%Y-%m-%d %H:%M:%S') Max exited with code $CODE" >> data/max_exits.log
  [[ -n "$STOPPING" || $CODE -eq 0 || $CODE -eq 130 || $CODE -eq 143 ]] && break
  NOW=$(date +%s)
  RECENT=($NOW)
  for T in $RESTARTS; do (( T > NOW - 600 )) && RECENT+=($T); done   # last 10 minutes only
  RESTARTS=($RECENT)
  if (( ${#RESTARTS} > 5 )); then
    echo "✗ Max keeps stopping (${#RESTARTS} times in 10 minutes); not restarting him again." | tee -a data/max_exits.log
    break
  fi
  if pgrep -f "^python -m max\.main" >/dev/null; then
    echo "Another Max is already running; not starting a second." | tee -a data/max_exits.log
    break
  fi
  echo "↻ $(date '+%H:%M:%S') Max stopped unexpectedly (code $CODE); starting him again in 5 s…"
  sleep 5
  [[ -n "$STOPPING" ]] && break
done
