#!/bin/bash
# The development standards check (docs/standards/README.md): runs every tools/standards/check_<area>.py on what this
# branch changed since its merge-base with the base ref (default origin/main), plus staged and untracked changes.
# A violation prints "RULE-ID path:line message"; one not listed in tools/standards/baseline_<area>.txt fails the check.
# Baselines only shrink: fix a listed violation in code you touch and drop its line, never add lines by hand
# (an owner-approved exception goes in docs/standards/exceptions.md and the baseline together).
# usage: bash tools/standards/check.sh [--base <ref>] [--all]       exit 0 only when no new violation
#        bash tools/standards/check.sh --selftest                    each checker proves its rules fire on bad samples
R="$(git rev-parse --show-toplevel)"; cd "$R" || exit 2
export PYTHONIOENCODING=utf-8
args=(); base=origin/main
while [ $# -gt 0 ]; do case "$1" in --base) base="$2"; shift 2;; *) args+=("$1"); shift;; esac; done
fail=0; n=0
for c in tools/standards/check_*.py; do
  [ -f "$c" ] || continue
  area=$(basename "$c" .py); area=${area#check_}
  if printf '%s\n' "${args[@]}" | grep -qx -- --selftest; then out=$(python -I "$c" --selftest 2>&1); rc=$?
  else out=$(python -I "$c" --base "$base" "${args[@]}" 2>&1); rc=$?; fi
  v=$(printf '%s\n' "$out" | grep -cE '^[A-Z]+-[0-9]+ ')
  echo "standards $area rc=$rc violations=$v"
  [ "$rc" = 0 ] || { fail=1; printf '%s\n' "$out" | grep -E '^[A-Z]+-[0-9]+ |rror' | head -12 | cut -c1-220; }
  n=$((n+1))
done
[ $n -gt 0 ] || { echo "standards: no checkers found"; exit 2; }
echo "standards: $([ $fail = 0 ] && echo PASS || echo FAIL) ($n checkers, base $base)"
exit $fail
