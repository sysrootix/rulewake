#!/bin/sh
set -eu
tool="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)/rulewake.py"
project="$(mktemp -d)"
trap 'rm -rf "$project"' EXIT
printf '# Test with unittest\n' > "$project/AGENTS.md"
python3 "$tool" ack --project "$project" --session codex-yesterday
printf '# Test with unittest and run the demo\n' > "$project/AGENTS.md"
python3 "$tool" ack --project "$project" --session claude-today
rc=0
python3 "$tool" check --project "$project" --session codex-yesterday || rc=$?
test "$rc" -eq 1
python3 "$tool" check --project "$project" --session claude-today
