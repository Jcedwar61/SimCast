#!/usr/bin/env bash
# Run SimCast's tests. Each one uses a throwaway settings folder, never your real one.
#   tools/run_tests.sh          offline tests (a minute or two)
#   tools/run_tests.sh --gui    + the real window (needs a display; on Linux: xvfb-run and python3-tk)
# PYTHON=... picks the interpreter (the window test needs tkinter).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/.." && pwd)"
PY="${PYTHON:-python3}"; GUI=0
for a in "$@"; do case "$a" in --gui) GUI=1;; esac; done
# They don't depend on each other, so they all run at the same time; the results come in the order below.
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
names=()
run() {
  local n="${#names[@]}"; names+=("$1"); shift
  { "$@" >"$OUT/$n.log" 2>&1; echo $? >"$OUT/$n.exit"; } &
}
cd "$HERE/tests"
# pyflakes exits 1 on findings and on its own errors; a missing pyflakes must fail too, not pass silently
run "syntax (pyflakes)" bash -c "'$PY' -c 'import pyflakes' || { echo 'Error: pyflakes is not installed for $PY (pip install pyflakes)'; exit 1; }
  '$PY' -m pyflakes '$REPO/sim_cast.py' '$REPO/simcast'"
run "demo race (--test)" bash -c "APPDATA=\$(mktemp -d) '$PY' '$REPO/sim_cast.py' --test --laps 4 >/dev/null"
run "test_simcast" "$PY" test_simcast.py
run "test_history" "$PY" test_history.py
run "test_simhub" "$PY" test_simhub.py
run "test_free_ai" "$PY" test_free_ai.py
run "test_regressions" "$PY" test_regressions.py
run "test_races" "$PY" test_races.py
run "test_pauses" "$PY" test_pauses.py
run "release notes" bash -c "v=\$(sed -n 's/^APP_VERSION = \"\(.*\)\"\$/\1/p' '$REPO/simcast/app.py'); '$REPO/tools/release_notes.sh' \"\$v\" | grep -q ."
if [ "$GUI" = 1 ]; then
  if command -v xvfb-run >/dev/null && [ -z "${DISPLAY:-}" ]; then run "gui_test_simcast" xvfb-run -a -s "-screen 0 1400x950x24" "$PY" gui_test_simcast.py
  else run "gui_test_simcast" "$PY" gui_test_simcast.py; fi
fi
wait
pass=0; failed=()
for n in "${!names[@]}"; do
  if [ "$(cat "$OUT/$n.exit" 2>/dev/null)" = 0 ]; then pass=$((pass+1)); echo "PASS  ${names[$n]}"
  else failed+=("${names[$n]}"); echo "FAIL  ${names[$n]}"
    grep -E "^FAIL |Traceback|Error|\.py:[0-9]+:" "$OUT/$n.log" | head -8 | sed 's/^/        /'; fi
done
echo; echo "$pass passed, ${#failed[@]} failed${failed:+: ${failed[*]}}"
[ "${#failed[@]}" = 0 ]
