> 발췌: `docs/design/fx-rulings.md`(FX 판정 기록)의 앞 두 절. 도구 방식과 스킬 방식을 나란히 만들어 비교한 결과와, 그 뒤 정한 표준 경로다.

# FX rulings ledger

The one place that maps each owner FX ruling to what enforces it. A new owner remark on an effect becomes a row here the same turn,
plus a numeric check (`data/fx_qa.txt`, `tools/fx_qa/check.py`) where it can be measured, else a rubric line
(`tools/fx_qa/rubric.md`). Plan: `docs/plans/2026-11-16-fx-qa.md`.

## Standard FX route (owner 2026-11-17: 스킬 방식)
The owner and the director compared the two routes blind on fx_big_ult_hammer, fx_ougi_comet and gk_wt_slam. The skill-way
sheets beat the template tool's on all three, and the owner picked "스킬 방식으로". Every new or reworked FX now takes this route:
1. An agent authors the effect directly with the `sb-pixelfx` skill (code-drawn frames, as in `tools/fx_skillctl/*.py`). It
   works from the shipped composition (`git show <ref>:assets/sprites/<sheet>.png`) or from owner-approved materials
   (fx_meteor3 r2, the greatsword D kit). It keeps the sheet's contract: name, canvas, pivot, frame count, duration and hit frame.
2. Checklist: `docs/standards/fx.md` (FX-01..14).
3. The numeric gate runs automatically: `python tools/fx_qa/check.py <png|folder>`, 0 FAIL.
4. The director checks one side-by-side board: shipped | new, at 3x and in real time
   (`python tools/fx_skillctl/side.py ...`). The owner sees a GIF on request.
5. The template tool (`tools/fx_d` artpart / templates) and the LLM judge stack (`tools/fx_qa/onepass.py`, `judge.py`,
   `compare.py` boards) are frozen and advisory only. They are no longer a pass condition.
A/B record (lane fx-skillctl, 2026-11-17): the skill way made the 3 sheets in about 14 min of wall-clock time. The tool route
took about 2 h and failed the identity read on 2 of the 3 sheets.

## The loop for every new effect (owner 2026-11-16)
1. Numeric gate: `python tools/fx_qa/check.py <sheet|folder>`. Exit 0 = every sheet passes, 1 = a FAIL, 2 = nothing judged or a
   usage error. Fix every FAIL before step 2.
2. Visual review: `python tools/fx_qa/look.py <sheet> --out DIR`, then a fresh agent runs `tools/fx_qa/review_prompt.md` on
   the contact and GIFs and returns JSON.
3. Fix the reviewer's single `worst` line, then go back to step 1. At most 6 rounds. After 6 rounds, show the owner the last
   round with the open lines named.
4. Impact gate (owner 2026-11-17, plan `docs/plans/2026-11-17-fx-compare-gate.md`): `python tools/fx_qa/compare.py <sheet>
   --board DIR`. Compare mode: a replacement may not be weaker than the shipped version (`impact_base`, default the merge base).
