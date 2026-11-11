#!/bin/sh
# Runs a git-guard script with the first Python 3 interpreter that actually works.
#
# Usage: sh run.sh [--soft] <script.py> [args...]
#
# Windows has a python3.exe stub (an App Execution Alias) that only prints "Python was not found"
# and exits 49, so each candidate is tested by running it rather than by `command -v`.
# Without a working interpreter the hook exits 2, which blocks the tool call: a guard that cannot
# run must not let everything through. --soft exits 0 instead, for events where blocking makes no
# sense (SessionStart, Stop).

soft=0
if [ "$1" = "--soft" ]; then
  soft=1
  shift
fi
script_dir=$(dirname "$0")
script="$1"
shift

for candidate in python3 python py; do
  if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
    exec "$candidate" "$script_dir/$script" "$@"
  fi
done

echo "git-guard: no working Python 3 interpreter found (tried python3, python, py)." >&2
[ "$soft" -eq 1 ] && exit 0
echo "Blocking this command to stay safe. Ask the user to install Python 3 or fix PATH." >&2
exit 2
