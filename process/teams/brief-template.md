# 에이전트 브리프 템플릿

브리프 = 첫 줄 `Load .claude/skills/sb-lane/SKILL.md, then <team skill>.` + 목표(오너 원문 인용) + 읽을 문서 경로 + 표준 절 + 범위 + 아래 공통 규칙 + 검증 + 보고 형식. 결과물 내용을 붙여 넣지 말고 경로를 준다. 같은 기능을 여러 레인이 나눠 만들면 브리프마다 같은 계약(데이터 형식, 이름, 좌표의 원본 위치)을 적는다.

## 공통 규칙 블록 (그대로 붙인다)

```
First load .claude/skills/sb-lane/SKILL.md (lane SOP: start, skeleton-first, image route and quota order, review rounds, director board and GO, land queue, RESUME, report) and the team skill named in this brief.
Standards: read docs/standards/README.md and the sections for this work (<code.md / logic.md / data.md / visual.md / audio.md / writing.md>). Build it the one way they describe; where a rule cannot fit, write the case into docs/standards/exceptions.md in the same commit instead of deviating silently. Report the README completion checklist.
Read the repo CLAUDE.md first. Work only in your own lane worktree: `bash tools/git/lane.sh new <dir> lane/<name> origin/main` (never edit, checkout, reset, stash or clean in the main checkout or another lane's worktree; never git stash in this repo).
Claims: `bash tools/git/claim.sh take <file> --note <name>` before editing a shared file; if refused, wait and retry or hand the change to the holder through the main session. Never SB_CLAIMS=off, never --no-verify, never force-push, never reset or amend main.
Heavy jobs (builds, bakes, selftest, game runs) only through `bash tools/heavy.sh <command>`. Game only headless and muted: --selftest, hidden --autoplay/--sim, never --show, never set SLATE_SOUND, never open a window. Never touch %APPDATA%\SlateBrawler\profile.json.
Link, don't hardcode; one master definition per number/name/art; no content reuse between bosses, planets or dungeons (CLAUDE.md development rules 6-8).
Remove code your change makes dead. Keep existing features working. On-screen text follows docs/design/voice-guide.md.
Show changes as headless preview PNGs (out folder outside the repo) instead of deploying.
Land: `bash tools/git/land.sh --verify "bash tools/integ/verify.sh <tag>"` (verify runs build, ns21, selftest, loc, glyphs and tools/standards/check.sh). Tick the plan's checkboxes with evidence in the same landing.
Commit trailer: Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Report in Korean, concise: landed sha, verify line, what changed, preview paths, standards checklist, what is not done.
```

## 종류별 추가 문장

- 아트·FX: `Standards visual.md (VIS rules); run python tools/standards/check_art.py --base origin/main before landing; bake through tools/heavy.sh; keep sprite names, frame sizes, counts and pivots unless the plan changes them.`
- 보스·전투: `Standards logic.md + visual.md; perf: bash tools/heavy.sh bash tools/perf_gate.sh --held --mg --only <Boss|field> before landing, gate line in the plan.`
- 데이터: `Standards data.md: follow the existing grammar; parsers fail with file:line.`
- 저장 형식 변경: `Standards code.md (save rules): bump the profile version with a lossless migration and a selftest that loads a fixture of the old version.`
- 여러 레인이 한 기능을 나눌 때: `Contract: <data files and owners, names, where each coordinate/number lives>. Do not edit files another lane of this feature owns; send the change through the main session.`
