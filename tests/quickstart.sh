#!/usr/bin/env bash
# The README quick start, step by step, as a new user runs it (after
# `make test`).  CI runs this on Linux, macOS and Windows (MSYS2).
#
#   bash tests/quickstart.sh            uses python3, like the README
#   PYTHON=python bash tests/quickstart.sh
set -euo pipefail
cd "$(dirname "$0")/../examples/clap_switch"
T="${PYTHON:-python3} ../../tools/rbtune.py"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
if [ -e .rbtune ]; then
  echo "examples/clap_switch/.rbtune exists (a run of yours?): move it away first" >&2
  exit 1
fi

$T init | tee "$tmp/init"
grep -q "fidelity OK" "$tmp/init"
$T report --limit 3
$T try CLAP_WINDOW_MS=570 --why "music beats are ~600 ms apart" | tee "$tmp/try"
grep -q "KEPT" "$tmp/try"
$T check | tee "$tmp/check"
grep -q "verdict:" "$tmp/check"
$T view
test -s .rbtune/workbench.html
rm -rf .rbtune
echo "quick start OK"
