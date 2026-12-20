#!/bin/bash
# File claims (checkout-style) shared by every session through `git config sb.lockdir`/claims/.
# usage:
#   bash tools/git/claim.sh take <file...> [--note "..."]   claim for this worktree's branch; exit 3 + holder if another branch has it
#   bash tools/git/claim.sh release [file...] [--landed]    drop this branch's claims (default all; --landed keeps files with uncommitted changes)
#   bash tools/git/claim.sh who [file...|--all] [--tsv]     list claims (default: this branch's)
#   bash tools/git/claim.sh check <file...>                 exit 0 free or mine, 3 held by another (prints the hand-off)
#   bash tools/git/claim.sh gc [--dry]                      drop claims of landed / gone lanes and 24 h+ claims with no commit
# Mode: git config sb.claims warn|enforce|off (default warn); env SB_CLAIMS overrides. Rules: docs/process/multi-session-git.md
here=$(cd "$(dirname "$0")" && pwd -W 2>/dev/null || pwd)
[ $# -gt 0 ] || { sed -n '2,9p' "$0"; exit 2; }
py=$(command -v python || command -v python3 || command -v py) || { echo "claim.sh: python 이 없다" >&2; exit 1; }
exec "$py" "$here/claim.py" "$@"
