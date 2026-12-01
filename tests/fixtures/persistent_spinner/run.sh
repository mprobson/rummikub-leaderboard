#!/usr/bin/env bash
# Answers init with ready, then busy-spins for a long time on any turn
# (used to observe that suspend actually stops the process).
while IFS= read -r line; do
  case "$line" in
    *'"type": "init"'*) echo '{"type": "ready"}' ;;
    *'"type": "turn"'*) python3 -c 'import time
end = time.time() + 60
while time.time() < end:
    pass' ;;
    *'"type": "game_over"'*) exit 0 ;;
  esac
done
