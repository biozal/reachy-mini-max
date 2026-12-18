#!/bin/zsh
# Back up Max's memory automatically every day (macOS launchd agent).
#
#   ./scripts/schedule_backup.sh            # install: daily at 03:30 (catches up after sleep)
#   ./scripts/schedule_backup.sh 21:15      # install at another time
#   ./scripts/schedule_backup.sh --status   # is it installed? last log lines
#   ./scripts/schedule_backup.sh --remove   # uninstall
#
# Backups go to BACKUP_DIR in max/config.py (or MAX_BACKUP_DIR, which is saved into the job
# if it's set when you install). The log is data/backups/backup.log.
set -e
cd "$(dirname "$0")/.."
ROOT="$PWD"
LABEL="com.reachy-mini-max.backup"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$ROOT/data/backups/backup.log"

case "$1" in
  --remove)
    launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"; echo "✓ Daily backup removed."; exit 0 ;;
  --status)
    if launchctl print "gui/$UID/$LABEL" >/dev/null 2>&1; then echo "✓ Daily backup is installed ($PLIST)."
    else echo "Daily backup is not installed."; fi
    [ -f "$LOG" ] && { echo "Last log lines:"; tail -5 "$LOG"; }
    exit 0 ;;
esac

TIME="${1:-03:30}"
HOUR=$((10#${TIME%%:*})); MINUTE=$((10#${TIME##*:}))
mkdir -p "$ROOT/data/backups" "$HOME/Library/LaunchAgents"
ENV_XML=""
if [ -n "$MAX_BACKUP_DIR" ]; then
  ENV_XML="<key>EnvironmentVariables</key><dict><key>MAX_BACKUP_DIR</key><string>$MAX_BACKUP_DIR</string></dict>"
fi

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$ROOT/.venv/bin/python</string>
    <string>$ROOT/scripts/backup_memory.py</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MINUTE</integer></dict>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
  $ENV_XML
</dict>
</plist>
EOF

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
printf "✓ Max's memory will be backed up every day at %02d:%02d (log: %s).\n" $HOUR $MINUTE "$LOG"
