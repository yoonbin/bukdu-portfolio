> 발췌: 프로젝트 CLAUDE.md(모든 에이전트가 따르는 규칙)에서 이 저장소와 관련된 줄만 옮겼다. 긴 줄은 "…"로 줄였다.

# Slate Brawler (북두 / DIPPER) — project rules

Team skills live in `.claude/skills/` (sb-art, sb-boss, sb-ui, sb-integrate, sb-director ...). This file holds the rules every agent must follow; details are in the linked docs.

## Standards first (owner 2026-11-16)

Owner: "코딩할떄는 모두가 같은 가이드라인을 통해 코딩규칙을 준수하면서 코딩하게 해줘. 일관성이 중요하니까 각기 다른방식으로 맘대로 개발하면 하나의 결과물이지만 뒤죽박죽 따로놀거아냐. 로직도마찬가지고 도트나 이펙트 그래픽적인 시각요소도 하나처럼 일관성있게 움직여야해."

1. Before any change, read `docs/standards/README.md` and the sections for the work (code, logic, data, visual, audio, writing). They are the single source of how things are built here; skills and design docs link to them.
2. Build it the one way the standard describes. Where a rule cannot fit, record the case in `docs/standards/exceptions.md` in the same commit; never deviate silently.
3. Before landing, `bash tools/standards/check.sh` (also run by `tools/integ/verify.sh`): no new violation on the lines you changed. Baselines in `tools/standards/baseline_*.txt` only shrink.
4. Lane briefs use `.claude/skills/sb-director/brief-template.md`, which names the standard sections and asks for the completion checklist.

## PC load, parallel lanes, handoff (excerpt)

- **PC load (owner 2026-11-07, "PC가 꺼질 만큼 부하가 주는 작업은 하지 마"; the PC powered off under agent load at 10:46 and 11:23, Kernel-Power 41):** at most 6 agents work at once and up to THREE heavy jobs at a time … heavy jobs (builds, bakes, Unity batchmode, game runs) take one of the slots … Run heavy commands with `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 SLATE_BAKE_WORKERS=1` and `dotnet build -m:1`. … No redundant work: reviewers judge the builder's previews and diff, they do not rebuild or re-bake; no repeated full-sheet re-bakes when one module changed; delete scratch build folders you no longer need.
- RAM gate (2026-11-07 23:00, measured: on this 16 GB box RAM runs out before CPU): spawn an agent or take a heavy slot only while Available RAM > 1500 MB. …
- One command for the slot loop above (2026-11-11): `bash tools/heavy.sh <command>` takes a slot in the folder `git config sb.lockdir` (shared by all sessions, with the RAM gate, single-thread env and release on exit; `--solo` takes all three for the Unity player build). Use it instead of pasting the loop.
- Several main sessions work at once (owner 2026-11-11: "Git을 적극 활용해서 여러 세션에서 나눠서 작업하더라도, 이어받아서 작업하더라도 충돌 안 나고 롤백 안 당하게"). Rules and tools: `docs/process/multi-session-git.md`. In short: one session per worktree (never edit, checkout, reset, stash or clean in another session's worktree; the main checkout belongs to one session, the others use their own `integ/<topic>` worktree made with `tools/git/lane.sh new`); main only moves forward (no forced push, no `reset --hard` on main, no amend of a pushed commit; undo with `git revert`); the lander resolves conflicts on its own branch keeping both sides (never a whole-file `--ours`/`--theirs`); land on main with `bash tools/git/land.sh --verify "<command>"` …; commit often and back integration branches up with `tools/git/lane.sh save`; before taking over a lane read `tools/git/lane.sh who` and leave any worktree with fresh uncommitted files alone. …
- File claims (owner 2026-11-12: "다른세션에서 A파일을 수정하고 있으면 다른세션에 ... 같이 작업해달라고 넘기는거지"): a file another lane has claimed is never edited here; hand the change to the holder. `bash tools/git/claim.sh check|take|who|release|gc`; the Claude hook claims on edit, `pre-commit` on commit, `land.sh` releases. …
- Handoff-ready at all times (owner 2026-11-12): another session, with no shared chat or memory, must be able to pick up any work at any moment from git alone.
  - Commit wip at every meaningful step (never leave work only uncommitted) and back the lane branch up on origin (`tools/git/lane.sh save`, or `git push origin <branch>:refs/heads/handoff/<topic>` from the main checkout).
  - The plan doc (`docs/plans/<date>-<topic>.md`) is always current: every open lane lists its branch, worktree, what is done, what is left and its exact verify/land command. Owner decisions go into the plan or a ledger the same turn, never only into chat or memory.
  - Usage limit pacing (owner 2026-11-13: "96퍼센트에서 멈추고 정확한 리셋시간에 재개해"): at 96% the director starts nothing new, tells running lanes to wip-commit, `lane.sh save` and stop (in-flight lands may finish), and writes the handoff note below. …
  - Before a usage limit, a session end or a long pause: write or refresh `docs/handoff/<date>-<topic>.md` (how to resume, lane table, next steps, easy-to-miss owner decisions), commit and push main.
