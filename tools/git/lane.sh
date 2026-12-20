#!/bin/bash
# Lanes for multi-session work: one worktree and one branch per lane, owner noted in git itself.
# usage:
#   bash tools/git/lane.sh new <dir> <branch> [base] [--note "owner / scope"]   new worktree + branch
#   bash tools/git/lane.sh take <branch> --note "owner / scope"                 note who owns an existing lane
#   bash tools/git/lane.sh who [hours]        lanes touched in the last N hours (default 24), with owner notes and file claims
#   bash tools/git/lane.sh sync               merge origin/main into the current branch (never rebase)
#   bash tools/git/lane.sh save               back the current branch up on origin (not main)
# Rules: docs/process/multi-session-git.md
set -e
cmd="$1"; shift || true
wtroot=$(git config sb.wtroot || echo "<wtroot>")

note_of() { git config "branch.$1.description" 2>/dev/null | head -n 1; }

case "$cmd" in
  new)
    dir="$1"; br="$2"; shift 2
    base=HEAD; note=""
    while [ $# -gt 0 ]; do
      case "$1" in --note) note="$2"; shift 2 ;; *) base="$1"; shift ;; esac
    done
    [ -n "$dir" ] && [ -n "$br" ] || { echo "usage: lane.sh new <dir> <branch> [base] [--note ..]" >&2; exit 2; }
    if git show-ref -q --verify "refs/heads/$br"; then
      echo "lane.sh: 브랜치 $br 가 이미 있다. 담당: $(note_of "$br"). 남의 레인이면 새 이름으로 만든다." >&2; exit 1
    fi
    git worktree add -q -b "$br" "$wtroot/$dir" "$base"
    [ -n "$note" ] && git config "branch.$br.description" "$note"
    echo "lane: $wtroot/$dir [$br] from $(git rev-parse --short "$base")"
    ;;
  take)
    br="$1"; shift
    [ "$1" = "--note" ] && [ -n "$2" ] || { echo "usage: lane.sh take <branch> --note \"owner / scope\"" >&2; exit 2; }
    old=$(note_of "$br")
    git config "branch.$br.description" "$2"
    echo "lane: [$br] $2${old:+ (이전: $old)}"
    ;;
  who)
    hours="${1:-24}"; now=$(date +%s)
    # file claims per lane (tools/git/claim.sh), one python run for all lanes
    claims=$([ -n "$(git config sb.lockdir)" ] && bash "$(dirname "$0")/claim.sh" who --all --tsv 2>/dev/null)
    git worktree list --porcelain | awk '/^worktree /{w=substr($0,10)} /^branch /{print substr($2,12) "\t" w}' |
    while IFS=$'\t' read -r br wt; do
      t=$(git log -1 --format=%ct "$br" 2>/dev/null || echo 0)
      [ $(( (now - t) / 3600 )) -lt "$hours" ] || continue
      dirty=$(git -C "$wt" status --porcelain 2>/dev/null | wc -l)
      mine=$(printf '%s\n' "$claims" | awk -F'\t' -v b="$br" '$1==b{print $2}')
      cl=""
      if [ -n "$mine" ]; then
        n=$(echo "$mine" | wc -l); more=""; [ "$n" -gt 3 ] && more=", ..."
        cl="  claims=$n: $(echo "$mine" | head -3 | paste -sd, -)$more"
      fi
      printf '%s  %-28s dirty=%-3s %s  | %s%s\n' "$(git log -1 --format='%cd' --date=format:'%m-%d %H:%M' "$br")" "$br" "$dirty" "$(note_of "$br")" "$wt" "$cl"
    done | sort -r
    ;;
  sync)
    br=$(git rev-parse --abbrev-ref HEAD)
    git fetch -q origin
    git merge --no-edit origin/main
    echo "lane: [$br] 에 origin/main 반영 ($(git rev-parse --short origin/main))"
    ;;
  save)
    br=$(git rev-parse --abbrev-ref HEAD)
    [ "$br" != "main" ] && [ "$br" != "HEAD" ] || { echo "lane.sh save: 레인 브랜치에서만 쓴다. main은 tools/git/land.sh" >&2; exit 1; }
    git push -q origin "HEAD:refs/heads/$br"
    echo "lane: [$br] $(git rev-parse --short HEAD) 를 origin에 백업"
    ;;
  *)
    sed -n '2,9p' "$0"; exit 2 ;;
esac
