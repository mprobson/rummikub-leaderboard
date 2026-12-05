#!/usr/bin/env bash
# Simulates a compiled submission: the first invocation per game scratch pays a
# "compile" (sleep), cached in $TMPDIR like examples/cpp/run.sh does.
set -euo pipefail
cache="${TMPDIR:-/tmp}"
if [ ! -f "$cache/slowbuild-marker" ]; then
  sleep 2
  touch "$cache/slowbuild-marker"
fi
printf '{"draw":true}\n'
