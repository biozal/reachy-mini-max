#!/bin/zsh
# Wake Max early from a nap (mic and camera off): he can't hear you then, so this is the way.
pkill -USR1 -f "^python -m max\.main" && echo "Woke Max up." || echo "Max isn't running."
