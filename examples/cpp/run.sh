#!/usr/bin/env bash
# Compiles the player (cached in the writable scratch dir) and runs it.
# $TMPDIR is provided by the engine and persists for the whole game, so the
# compile cost is paid once per game, not once per turn.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cache="${TMPDIR:-/tmp}"
bin="$cache/rummikub-example-cpp"
if [ ! -x "$bin" ]; then
  c++ -std=c++17 -O2 -o "$bin" "$here/player.cpp"
fi
exec "$bin"
