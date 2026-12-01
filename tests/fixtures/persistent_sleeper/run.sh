#!/usr/bin/env bash
# Answers init with ready, then sleeps forever on any turn message.
while IFS= read -r line; do
  case "$line" in
    *'"type": "init"'*) echo '{"type": "ready"}' ;;
    *'"type": "turn"'*) sleep 30 ;;
    *'"type": "game_over"'*) exit 0 ;;
  esac
done
