#!/bin/bash
# Run one heavy job (bake, build, game run, Unity) under the slot lock shared by every session, behind the RAM gate.
# usage: bash tools/heavy.sh [--solo] [--first] <command> [args...]
#   Slots: heavy.lock, heavy2.lock, heavy3.lock in the folder `git config sb.lockdir` (one folder for all sessions).
#   Gate: starts only while Available RAM > 1500 MB (last line of loadguard.log in that folder) and no unity.exclusive.
#   If loadguard.log is older than 2 minutes the guard is down: only the first slot is used, so heavy jobs run one at a time.
#   `git config sb.heavyslots 1|2` lowers the number of slots for every session (after a power-off under load).
#   While `owner.playing` exists in that folder (the owner is play-testing on this PC) no new heavy job starts.
#   --solo takes all three slots (the Unity player build).
#   Waiters queue first come, first served (a ticket in heavyq/): a lane chaining jobs back to back cannot starve the others.
#   --first: the ticket goes ahead of every waiting one (never ahead of a running job). Only tools/deploy.sh uses it, the
#   owner's deploy (2026-11-15 deploy-fast: its selftest call waited 760 s behind other sessions' builds for 43 s of work).
#   The command runs with single-thread maths and bake settings; the exit code is the command's.
#   Max runtime (2026-11-23: a game started without --selftest ran hidden 55 min in a slot and stalled every lane's queue):
#   a job still running after N minutes (counted from when it got its slot) has its own process tree killed (taskkill /T of
#   the pid this script started, nothing else), one line goes to stderr and <lockdir>/heavy.log, the slot is freed, exit 124.
#   N: --max-min N (0 = no limit, the job runs in the foreground exactly as before), else env SB_HEAVY_MAX_MIN, else
#   `git config sb.heavymaxmin`, else 45 (measured: docs/plans/2026-11-23-fix-heavy-guard.md). heavy.log also gets one line
#   per finished job (rc, seconds, command) to tune it. Tests only: SB_HEAVY_LOCKDIR, SB_HEAVY_MINUTE (seconds in a minute).
#   Idle watchdog (2026-11-23: a --solo IL2CPP build hung 47 min, Unity 42 s and il2cpp 40 s of CPU, all 3 slots held): when
#   the job's whole process tree (msys and Windows descendants, CPU of exited ones kept) used under S seconds of CPU in the
#   last I minutes, it is hung: stopped the same way, exit 124. A slow job that keeps burning CPU is never touched. I:
#   --idle-min I (0 = off), else env SB_HEAVY_IDLE_MIN, else `git config sb.heavyidlemin`, else 10; S: env SB_HEAVY_IDLE_CPU,
#   else `git config sb.heavyidlecpu`, else 5. On by default only with a max runtime (--max-min 0 alone switches both off).
#   A job that waits on purpose (RAM, network) touches the file $HEAVY_ALIVE now and then, which counts as activity; a helper
#   that polls all the time (tools/ramkeeper.py beside Unity) has its pid appended to $HEAVY_IGNORE, so its CPU (and its
#   subtree's) does not hide a hung build.
# Example: bash tools/heavy.sh python tools/make_sprites.py --only art_bk_craterck
solo=0; front=""; maxmin=""; idlemin=""
while :; do case "${1:-}" in --solo) solo=1; shift ;; --first) front=0; shift ;; --max-min) maxmin="${2:-}"; shift 2 ;;
  --idle-min) idlemin="${2:-}"; shift 2 ;; *) break ;; esac; done
[ $# -gt 0 ] || { sed -n '2,27p' "$0"; exit 2; }
G="git -C $(cd "$(dirname "$0")" && pwd -W)"   # the repo of this script (Windows form: MSYS_NO_PATHCONV is set below), whatever the caller's folder
[ -n "$maxmin" ] || maxmin="${SB_HEAVY_MAX_MIN:-$($G config sb.heavymaxmin)}"; maxmin="${maxmin:-45}"
[[ "$maxmin" =~ ^[0-9]+$ ]] || { echo "heavy.sh: --max-min / SB_HEAVY_MAX_MIN 는 0 이상의 정수(분): '$maxmin'" >&2; exit 2; }
if [ -z "$idlemin" ]; then
  if [ "$maxmin" = 0 ]; then idlemin=0; else idlemin="${SB_HEAVY_IDLE_MIN:-$($G config sb.heavyidlemin)}"; idlemin="${idlemin:-10}"; fi
fi
idlecpu="${SB_HEAVY_IDLE_CPU:-$($G config sb.heavyidlecpu)}"; idlecpu="${idlecpu:-5}"
[[ "$idlemin" =~ ^[0-9]+$ ]] && [[ "$idlecpu" =~ ^[0-9]+$ ]] || { echo "heavy.sh: --idle-min / SB_HEAVY_IDLE_CPU 는 0 이상의 정수: '$idlemin' '$idlecpu'" >&2; exit 2; }
SC="${SB_HEAVY_LOCKDIR:-$($G config sb.lockdir)}"
[ -n "$SC" ] && [ -d "$SC" ] || { echo "heavy.sh: git config sb.lockdir 가 없거나 폴더가 없다 (bash tools/git/install.sh --lockdir <폴더>)" >&2; exit 2; }
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 SLATE_BAKE_WORKERS=1 MSYS_NO_PATHCONV=1 PYTHONIOENCODING=utf-8
held=""
# Each held lock carries an `owner` file: "<tkn> <msys pid> <start> <command>". A job releases only the locks whose tkn
# is its own (2026-11-11: a job that ended late removed a lock another job had taken in the meantime), and a waiting job
# reclaims a lock whose owner process is gone (a holder killed without its EXIT trap kept every session waiting 25 min).
# A lock without an owner file (an older heavy.sh) is never reclaimed automatically.
tkn="$$-$(date +%s)-$RANDOM"
# The line ends with " winpid=<Windows pid>": a holder started from another bash (another Git install, another session's
# session) is not in this bash's /proc, and 2026-11-12 one such live lock was reclaimed; a lock is reclaimed only when
# neither pid is alive. (On the line, not in a file of its own: an older heavy.sh removes only `owner` before its rmdir.)
take() { mkdir "$SC/$1" 2>/dev/null || return 1; echo "$tkn $$ $(date +%T) ${*:2} winpid=$(cat /proc/$$/winpid 2>/dev/null)" > "$SC/$1/owner"; }
mine() { [ "$(cut -d' ' -f1 "$SC/$1/owner" 2>/dev/null)" = "$tkn" ]; }
drop() { mine "$1" && { rm -f "$SC/$1/owner"; rmdir "$SC/$1" 2>/dev/null; }; }
release() { for l in $held; do drop "$l"; done; rm -f "$ticket"; }
winalive() { [ -n "$1" ] && MSYS_NO_PATHCONV=1 tasklist /FI "PID eq $1" /NH 2>/dev/null | tr -s ' ' | grep -q " $1 "; }
reclaim() {
  local l o pid
  for l in heavy.lock heavy2.lock heavy3.lock; do
    o="$SC/$l/owner"; [ -f "$o" ] || continue
    pid=$(cut -d' ' -f2 "$o" 2>/dev/null)
    if [ -n "$pid" ] && [ ! -d "/proc/$pid" ] && ! winalive "$(grep -o 'winpid=[0-9]*' "$o" | cut -d= -f2)"; then
      echo "heavy.sh: $l 의 주인(pid $pid, $(cut -d' ' -f3- "$o" | cut -c1-60))이 없다. 회수한다." >&2
      rm -f "$o"; rmdir "$SC/$l" 2>/dev/null
    fi
  done
}
# The queue (2026-11-14: the slot went to whichever waiter polled first, and one lane chaining runs back to back kept the
# others waiting 35-90 min): each waiter drops a ticket named by its start time; only the oldest live ticket may take a slot.
# A ticket whose process is gone is removed by any waiter.
mkdir -p "$SC/heavyq"
ticket="$SC/heavyq/$front$(date +%s%N)-$tkn"   # names sort by time; a leading 0 sorts before them all (--first)
echo "$$ winpid=$(cat /proc/$$/winpid 2>/dev/null) ${*:1:3}" > "$ticket"
first() {
  local t pid
  for t in $(ls "$SC/heavyq" 2>/dev/null | sort); do
    pid=$(cut -d' ' -f1 "$SC/heavyq/$t" 2>/dev/null)
    if [ -n "$pid" ] && [ ! -d "/proc/$pid" ] && ! winalive "$(grep -o 'winpid=[0-9]*' "$SC/heavyq/$t" | cut -d= -f2)"; then
      rm -f "$SC/heavyq/$t"; continue
    fi
    [ "$SC/heavyq/$t" = "$ticket" ]; return
  done
  return 0
}
job=""; wd=""
# The job's tree: its msys descendants by /proc ppid (an msys exec starts a new Windows process, so the Windows parent chain
# breaks there and taskkill /T alone missed an msys `sleep`), each with its Windows tree (native children: hiddesk, Unity).
kids() { local p c; for p in "$@"; do echo "$p"; for c in $(grep -lx "$p" /proc/[0-9]*/ppid 2>/dev/null | cut -d/ -f3); do kids "$c"; done; done; }
killtree() {
  local p w all; all=$(kids "$1")
  for p in $all; do
    w=$(cat "/proc/$p/winpid" 2>/dev/null)
    [ -n "$w" ] && MSYS_NO_PATHCONV=1 taskkill /T /F /PID "$w" > /dev/null 2>&1
    kill -KILL "$p" 2> /dev/null
  done
}
stopjob() { [ -n "$wd" ] && kill "$wd" 2> /dev/null; [ -n "$job" ] && [ -d "/proc/$job" ] && killtree "$job"; }
trap release EXIT
trap 'stopjob; exit 130' INT TERM HUP   # the job runs in the background (below): a signal stops it before the slot is freed
waited=0
while :; do
  slots="heavy.lock heavy2.lock heavy3.lock"; ok=1
  case "$($G config sb.heavyslots)" in 1) slots="heavy.lock" ;; 2) slots="heavy.lock heavy2.lock" ;; esac
  age=$(( $(date +%s) - $(stat -c %Y "$SC/loadguard.log" 2>/dev/null || echo 0) ))
  if [ "$age" -gt 120 ]; then
    slots="heavy.lock"
    [ "$waited" = 0 ] && echo "heavy.sh: loadguard.log 가 ${age}초째 멈춰 있다. 한 번에 하나만 돌린다." >&2
  else
    a=$(tail -n 1 "$SC/loadguard.log" | grep -o "availMB=[0-9]*" | cut -d= -f2)
    [ "${a:-0}" -gt 1500 ] || ok=0
  fi
  [ -e "$SC/unity.exclusive" ] && ok=0
  [ -e "$SC/owner.playing" ] && ok=0   # the owner is playing: new heavy jobs wait (touch / rm the file)
  reclaim
  [ "$ok" = 1 ] && ! first && ok=0   # not this job's turn yet
  if [ "$ok" = 1 ]; then
    if [ "$solo" = 1 ]; then
      got=""; for l in heavy.lock heavy2.lock heavy3.lock; do take "$l" "$@" && got="$got $l"; done
      if [ "$(echo $got | wc -w)" = 3 ]; then held="$got"; break; fi
      for l in $got; do drop "$l"; done   # the free ones back, the ticket kept: release() dropped it too, and a --solo
      # waiter without a ticket waited behind every later single job (11-22 perf-a: 20 min and counting for a solo gate run)
    else
      for l in $slots; do take "$l" "$@" && { held="$l"; break 2; }; done
    fi
  fi
  sleep 15; waited=$((waited + 15))
  [ $((waited % 300)) = 0 ] && echo "heavy.sh: ${waited}초째 자리 대기 (availMB=${a:-?}, 잠금: $(ls -d "$SC"/heavy*.lock 2>/dev/null | wc -l))" >&2
done
rm -f "$ticket"
hlog() { echo "$(date '+%F %T') $*" >> "$SC/heavy.log" 2> /dev/null; }
t0=$(date +%s)
# the held slot, for a job that names its measured game to tools/loadguard.ps1 (`<lockdir>/<slot>.measured`, tools/perf_hitch.sh)
HEAVY_SLOT=$(echo $held | cut -d' ' -f1); export HEAVY_LOCKDIR="$SC" HEAVY_SLOT HEAVY_TKN="$tkn"
# treecpu <msys pid>: "<windows pid> <cpu seconds>" for the job's tree now: the winpids of its msys descendants, then every
# Windows process below them (wmic: one 0.3 s call for the whole table)
treecpu() {
  local roots ign; roots=$(for p in $(kids "$1"); do cat "/proc/$p/winpid" 2>/dev/null; echo; done | tr -s '\n' ' ')
  ign=$({ [ -f "$HEAVY_IGNORE" ] && tr -d '\r' < "$HEAVY_IGNORE"; } | while read -r q; do [ -n "$q" ] && { cat "/proc/$q/winpid" 2>/dev/null || echo "$q"; }; done | tr '\n' ' ')
  MSYS_NO_PATHCONV=1 wmic process get ProcessId,ParentProcessId,UserModeTime,KernelModeTime /format:csv 2>/dev/null | tr -d '\r' |
    awk -F, -v roots="$roots" -v ign="$ign" 'NR > 1 && NF >= 5 && $4 != "" { cpu[$4] = ($2 + $5) / 1e7; kid[$3] = kid[$3] " " $4 }
      END { n = split(roots, q, " "); for (i = 1; i <= n; i++) inq[q[i]] = 1; k = split(ign, g, " "); for (i = 1; i <= k; i++) ig[g[i]] = 1
            for (i = 1; i <= n; i++) { p = q[i]; if (!(p in cpu) || (p in ig)) continue; printf "%s %.2f\n", p, cpu[p]
              m = split(kid[p], c, " "); for (j = 1; j <= m; j++) if (!(c[j] in inq)) { inq[c[j]] = 1; q[++n] = c[j] } } }'
}
if [ "$maxmin" = 0 ] && [ "$idlemin" = 0 ]; then
  "$@"; rc=$?
else
  M="${SB_HEAVY_MINUTE:-60}"; lim=$((maxmin * M)); poll=5; [ "$M" -lt 60 ] && poll=1
  iw=$((idlemin * M))   # the idle window; the tree's CPU is sampled once a minute
  flag="${TMPDIR:-/tmp}/heavy-stopped-$tkn"; rm -f "$flag"
  export HEAVY_ALIVE="${TMPDIR:-/tmp}/heavy-alive-$tkn" HEAVY_IGNORE="${TMPDIR:-/tmp}/heavy-ignore-$tkn"; rm -f "$HEAVY_ALIVE" "$HEAVY_IGNORE"
  exec 3<&0; "$@" <&3 3<&- & job=$!; exec 3<&-   # the caller's stdin, not /dev/null (an & job's default)
  ( declare -A seen; st=(); sc=(); next=$t0
    while [ -d "/proc/$job" ]; do
      now=$(date +%s)
      if [ "$maxmin" != 0 ] && [ $((now - t0)) -ge "$lim" ]; then echo max > "$flag"; killtree "$job"; exit 0; fi
      if [ "$iw" -gt 0 ] && [ "$now" -ge "$next" ]; then
        next=$((now + M))
        while read -r w c; do   # keep each process's highest CPU, so a finished child's work still counts
          [ -n "$w" ] && awk -v a="$c" -v b="${seen[$w]:-0}" 'BEGIN { exit !(a > b) }' && seen[$w]=$c
        done < <(treecpu "$job")
        tot=$(for v in "${seen[@]}"; do echo "$v"; done | awk '{ t += $1 } END { printf "%.2f", t }')
        st+=("$now"); sc+=("$tot")
        while [ "${#st[@]}" -ge 2 ] && [ "${st[1]}" -le $((now - iw)) ]; do st=("${st[@]:1}"); sc=("${sc[@]:1}"); done
        alive=$(stat -c %Y "$HEAVY_ALIVE" 2>/dev/null || echo 0)
        if [ "${st[0]}" -le $((now - iw)) ] && [ "$alive" -le $((now - iw)) ]; then
          used=$(awk -v a="$tot" -v b="${sc[0]}" 'BEGIN { printf "%.1f", a - b }')
          if awk -v u="$used" -v s="$idlecpu" 'BEGIN { exit !(u < s) }'; then echo "idle $used" > "$flag"; killtree "$job"; exit 0; fi
        fi
      fi
      sleep "$poll"
    done ) & wd=$!
  wait "$job"; rc=$?
  [ -e "$flag" ] || kill "$wd" 2> /dev/null   # a stopping watchdog finishes the tree first (the job dies before its children)
  wait "$wd" 2> /dev/null; wd=""
  if [ -e "$flag" ]; then
    why=$(cat "$flag"); rm -f "$flag"; rc=124
    if [ "${why%% *}" = idle ]; then
      msg="heavy.sh: stopped as hung: its process tree used ${why#idle } s CPU in the last $idlemin min (idle watchdog, under $idlecpu s; --idle-min 0 = off): ${*:1:6}"
    else
      msg="heavy.sh: stopped after $maxmin min (max runtime; --max-min N to change, 0 = none): ${*:1:6}"
    fi
    echo "$msg" >&2; hlog "pid $$ slot$held $msg"
  fi
fi
[ -n "${HEAVY_ALIVE:-}" ] && rm -f "$HEAVY_ALIVE" "$HEAVY_IGNORE"
hlog "pid $$ done rc=$rc $(( $(date +%s) - t0 ))s max=${maxmin}m idle=${idlemin}m slot$held $(echo "${*:1:8}" | cut -c1-200)"
exit "$rc"
