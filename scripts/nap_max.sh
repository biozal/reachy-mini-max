#!/bin/zsh
# Put Max down for a nap without talking to him (mic and camera off), e.g. before a video.
#   scripts/nap_max.sh          # 10 minutes
#   scripts/nap_max.sh 30       # 30 minutes
# Wake him early with scripts/wake_max.sh.
cd "$(dirname "$0")/.." || exit 1
minutes=${1:-10}
mkdir -p data && echo $(( minutes * 60 )) > data/nap_request
pkill -USR2 -f "^python -m max\.main" && echo "Max is napping for $minutes minutes." || echo "Max isn't running."
