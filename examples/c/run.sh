#!/usr/bin/env bash
# Compiles the player (cached in the writable scratch dir) and runs it.
# $TMPDIR is provided by the engine and persists for the whole game, so the
# compile cost is paid once per game, not once per turn.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cache="${TMPDIR:-/tmp}"
bin="$cache/rummikub-example-c"
if [ ! -x "$bin" ]; then
  cc -O2 -o "$bin" "$here/player.c" "$here/vendor/cJSON.c"
fi
exec "$bin"
