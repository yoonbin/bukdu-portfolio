#!/bin/bash
# Land the current branch on main without touching anybody's checkout.
#   1. takes origin/main into this branch (conflicts are solved here, on the lander's side)
#   2. runs the verification command
#   3. checks that the landing does not collide with uncommitted files in the main checkout
#   4. pushes to origin main as a fast-forward (never forced; the pre-push guard also refuses)
# usage: bash tools/git/land.sh [--verify "<command>"] [--no-verify-docs-only] [--dry]
#   --verify "<cmd>"         command that must exit 0 (default: $SB_VERIFY)
#   --no-verify-docs-only    allowed only when every changed file is under docs/, tools/git/, .claude/ or is *.md
#   --verified <commit>      the verify command already passed at that commit; re-run only if build or test inputs changed since
#   --dry                    do everything except the push
# On the main checkout itself: fetch, merge origin/main, verify, push.
# Rules: docs/process/multi-session-git.md
set -e
verify="${SB_VERIFY:-}"; dry=0; docsonly=0
while [ $# -gt 0 ]; do
  case "$1" in
    --verify) verify="$2"; shift 2 ;;
    --no-verify-docs-only) docsonly=1; shift ;;
    --verified) seed="$2"; shift 2 ;;
    --dry) dry=1; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
cd "$(git rev-parse --show-toplevel)"
br=$(git rev-parse --abbrev-ref HEAD)
[ "$br" != "HEAD" ] || { echo "land.sh: 브랜치 위에서 실행한다 (detached HEAD)." >&2; exit 1; }
if [ -n "$(git status --porcelain --untracked-files=no)" ] && [ "$br" != "main" ]; then
  echo "land.sh: 커밋하지 않은 변경이 있다. 커밋한 뒤 다시 실행한다." >&2; exit 1
fi

# --verified <commit>: the verification command already passed at that commit of this branch; it is run again
# unless everything since then is documents or tooling (the tool checks the diff itself)
verified=""; [ -n "${seed:-}" ] && verified=$(git rev-parse --verify -q "$seed^{commit}") && git merge-base --is-ancestor "$verified" HEAD || verified=""
# paths that cannot change the build, the tests or the text checks (docs, art sources and generators, git tooling)
SKIP_RE='^(docs/|tools/git/|tools/ai_gen/|tools/art_src/|\.claude/|\.gitattributes$)|\.md$'
# file claims of this branch end with the landing (files with uncommitted changes stay claimed)
# git config sb.prebuild on: after a landing, build the new main's player ahead in the background (tools/prebuild_player.sh:
# il2cpp, smoke and perf gate in a staging folder), so the next `build_player.sh --deploy` is a folder swap. Default off.
kick_prebuild() { [ "$(git config sb.prebuild)" = on ] && [ -f tools/prebuild_player.sh ] && bash tools/prebuild_player.sh --detach || true; }
# git config sb.fxtool on: after a landing that touched assets/ data/ src/ core/, bring the owner's review tool's data up to the new
# main in the background (tools/fxtool/sync.sh --quiet; its log <sb.wtroot>/out/fxtool/sync.log). Never blocks or fails the landing.
kick_fxtool() { [ "$(git config sb.fxtool)" = on ] && [ -f tools/fxtool/sync.sh ] && echo "$changed" | grep -qE '^(assets|data|src|core)/'   && { (nohup bash tools/fxtool/sync.sh --quiet > /dev/null 2>&1 &) ; echo "land: fxtool sync 시작 (배경)"; } || true; }
release_claims() { [ -f tools/git/claim.sh ] && [ -n "$(git config sb.lockdir)" ] && bash tools/git/claim.sh release --landed --quiet || true; }
# One code landing at a time, first come first served (2026-11-14: lands verifying side by side lost the push race to each
# other again and again, each loss costing a 25-minute verify). A landing that runs the verify waits for a ticket in
# <sb.lockdir>/landq; documents-only landings and the main checkout skip the queue. A ticket whose process is gone is dropped.
LQ=""; SCL="$(git config sb.lockdir 2>/dev/null)"
if [ "$docsonly" = 0 ] && [ -n "$verify" ] && [ -n "$SCL" ] && [ -d "$SCL" ] && [ "$br" != "main" ]; then
  mkdir -p "$SCL/landq"
  LQ="$SCL/landq/$(date +%s%N)-$$"
  echo "$$ winpid=$(cat /proc/$$/winpid 2>/dev/null) $br" > "$LQ"
  trap 'rm -f "$LQ"' EXIT
  lalive() { [ -d "/proc/$1" ] || { [ -n "$2" ] && MSYS_NO_PATHCONV=1 tasklist /FI "PID eq $2" /NH 2>/dev/null | tr -s ' ' | grep -q " $2 "; }; }
  lw=0
  while :; do
    head=""
    for t in $(ls "$SCL/landq" | sort); do
      { read -r p wp _ < "$SCL/landq/$t"; } 2>/dev/null || continue   # gone between ls and read (another lander dropped it): set -e ended land.sh, 11-23
      if ! lalive "$p" "${wp#winpid=}"; then rm -f "$SCL/landq/$t"; continue; fi
      head="$t"; break
    done
    [ "$SCL/landq/$head" = "$LQ" ] && break
    [ $((lw % 300)) = 0 ] && echo "land: 앞선 반영을 기다린다 ($(cut -d' ' -f3- "$SCL/landq/$head" 2>/dev/null), ${lw}초째)"
    sleep 20; lw=$((lw + 20))
  done
fi
for try in 1 2 3; do
  git fetch -q origin
  # only what is already on origin: another session's unpushed main commits are theirs to verify and push
  if ! git merge-base --is-ancestor origin/main HEAD; then
    echo "land: origin/main ($(git rev-parse --short origin/main)) 을 [$br] 에 합친다"
    git merge --no-edit origin/main || {
      echo "land.sh: 충돌. 양쪽 기능을 모두 살려 풀고 커밋한 뒤 다시 실행한다 (한쪽 버전으로 덮지 않는다)." >&2; exit 1; }
  fi
  ahead=$(git rev-list --count origin/main..main 2>/dev/null || echo 0)
  [ "$br" != "main" ] && [ "$ahead" -gt 0 ] && echo "land: 로컬 main에 아직 푸시 안 된 커밋 $ahead개가 있다(다른 세션 것). 건드리지 않는다. 그 세션은 푸시 전에 git pull로 받는다."

  changed=$(git diff --name-only origin/main HEAD)
  [ -n "$changed" ] || { echo "land: origin/main과 차이가 없다."; release_claims; exit 0; }

  if [ "$docsonly" = 1 ]; then
    bad=$(echo "$changed" | grep -vE '^(docs/|tools/git/|\.claude/)|\.md$|^\.gitattributes$' || true)
    [ -z "$bad" ] || { echo "land.sh: 문서 외 변경이 있어 검증을 생략할 수 없다:" >&2; echo "$bad" | head -10 >&2; exit 1; }
  elif [ -n "$verify" ]; then
    # after a lost race, verify again only if what arrived touches what the verification builds or reads
    if [ -n "$verified" ] && [ -z "$(git diff --name-only "$verified" HEAD | grep -vE "$SKIP_RE" || true)" ]; then
      echo "land: 그 사이 들어온 변경은 문서·도구뿐이라 검증을 다시 돌리지 않는다 ($(git rev-parse --short "$verified") 에서 통과)"
    else
      echo "land: 검증: $verify"
      bash -c "$verify" || { echo "land.sh: 검증 실패. main에 올리지 않았다." >&2; exit 1; }
      verified=$(git rev-parse HEAD)
    fi
  else
    echo "land.sh: 검증 명령이 없다. --verify \"<명령>\" 을 주거나, 문서만 바꿨으면 --no-verify-docs-only." >&2; exit 1
  fi

  # files that would vanish, for the lander to read before the push
  gone=$(git diff --name-only --diff-filter=D origin/main HEAD)
  if [ -n "$gone" ]; then
    echo "land: 이 반영으로 지워지는 파일 $(echo "$gone" | wc -l)개 (의도한 삭제인지 확인):"; echo "$gone" | head -15 | sed 's/^/    /'
  fi

  # the main checkout belongs to another session: its uncommitted files must not be in this landing
  mainwt=$(git worktree list --porcelain | awk '/^worktree /{w=substr($0,10)} /^branch refs\/heads\/main$/{print w}')
  if [ -n "$mainwt" ] && [ "$br" != "main" ]; then
    theirs=$(git -C "$mainwt" status --porcelain | cut -c4- | sed 's/^"//; s/"$//; s/.* -> //')
    hit=$(comm -12 <(echo "$changed" | sort) <(echo "$theirs" | sort) || true)
    if [ -n "$hit" ]; then
      echo "land.sh: main 체크아웃($mainwt)에 커밋 안 된 같은 파일이 있다. 그 세션이 받을 때 막힌다:" >&2
      echo "$hit" | sed 's/^/    /' >&2
      echo "  그 세션이 커밋한 뒤 다시 실행한다." >&2; exit 1
    fi
  fi

  echo "land: [$br] $(git rev-parse --short HEAD) -> origin/main (파일 $(echo "$changed" | wc -l)개)"
  [ "$dry" = 1 ] && { echo "land: --dry, 올리지 않았다."; exit 0; }
  if git push -q origin "HEAD:refs/heads/main"; then
    git fetch -q origin
    echo "land: 완료. origin/main = $(git rev-parse --short origin/main)"
    release_claims
    kick_prebuild
    kick_fxtool
    [ -n "$mainwt" ] && [ "$br" != "main" ] && echo "land: main 체크아웃 세션은 다음 푸시 전에 'git pull'(병합)로 받는다."
    exit 0
  fi
  echo "land: 그 사이 다른 세션이 main에 올렸다. 다시 합친다 ($try/3)."
done
echo "land.sh: 세 번 연속 밀렸다. 잠시 뒤 다시 실행한다." >&2; exit 1
