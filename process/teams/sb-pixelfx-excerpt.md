> 발췌: `.claude/skills/sb-pixelfx/SKILL.md`(FX 스킬)의 표준 경로 절. 스킬은 버전 태그(pixelfx-skill-v1..v4.3)로 올리고, 새 시트가 기존 것보다 낫지 않으면 기존 것을 유지한다(Keep D).

## Standard FX route (owner 2026-11-17: 스킬 방식; skill v4.2 after the 청룡 pillar rounds r00-r59, 2026-11-18)
**The order of work is one process, written once: `.claude/skills/sb-fxcraft/SKILL.md` section 4** (owner 2026-12-09: "어떤 에이전트가
스킬을 만들어도 한사람이 작업한것처럼"; pick by eye, find what the game draws, character and approved reference, fixed values in the
plan, optional design picture, make, in-game board, independent review, director, land). This section is the reference for its
step 6 (make): how to draw with fx_skillctl, the gates pregate runs and the polish rounds inside that step; the one-hand gate
`tools/fxcraft/hand.py` runs beside pregate there. Where the two seem to differ, sb-fxcraft's order wins and this file is fixed.
This route comes first, for player and boss skill FX alike, and overrides the D-standard build below where they differ. The rules
behind it are `docs/standards/fx.md` FX-01..14 and its section 7 (author rules); the ruling is in `docs/design/fx-rulings.md`.

**Route.** Draw the frames in code, one script a sheet, with the shared helpers in `tools/fx_skillctl/` (`skl.py` drawing and
output, `board.py` boards and contracts). Start from the shipped composition (`git show f81eca5:assets/sprites/<sheet>.png`) or
owner-approved materials (fx_meteor3 r2, the greatsword D kit). Keep the contract (`board.contract(name)`: frames, canvas, holds,
hit frame; the pivot from the code or boss spec). Then, in this order:
0. **Name the skill's type and temporal character first (skill v4.2; owner 2026-11-18: "스킬의 성향과 특성에 따라 이펙트 구현 방향도
   정해야한다 ... 방향성 잘 모르겠으면 무료에셋이나 유료에셋의 썸네일 미리보기 같은것들을 한번 쭉 훑어서 학습해").** Is it sustained or
   travelling (it stays: a pillar, a beam, a storm that holds, a crawl) or a one-shot (one hit, then gone)? Write it in the data:
   the `arch` row and, when the holds loop flag does not already say it, a `life <sheet> sustained|oneshot` row in
   `data/fx_qa.txt`. Before drawing a new FX type, or when the direction is unclear, do a reference sweep: look through free and
   paid asset previews for that skill type (itch.io, Unity Asset Store, OpenGameArt, ACON, ...) and note the common traits per
   type in a reference note under `docs/design/art/`, direction only, no pixels copied (lightning: `docs/design/art/fx-reference-lightning.md`, 31 assets).
1. `python tools/fx_skillctl/pregate.py <png|dir> [--as NAME]` until it says PASS. It runs everything verify runs at land, in one
   pass: check.py, compare vs pre-D and vs the current D, VIS-30 coarse, the pixel-perfect doubles gate. It prints the rows the
   land will need (`impact_redesign`, `impact_judge`, tile `exempt ... clip`) and why. Never show a board before this. Every
   copy is judged under its own name: `_xNNN` size copies, turned `_rNN`/`_v` copies, `_hi`/`_fine` twins (the twin checks, the
   standards, the doubles). Each run appends to `pregate_history.tsv` in the kit out dir.
2. **Polish in sets of 3 rounds per direction (skill v4.1; owner 2026-11-18: "다듬기는 3번을 한 프로세스로 치고 그 이후는 사실 방향성의 문제").** Each round:
   render, pregate, then look at your own board as the director will: the 3x strip, the 1x in-arena composite on the boss's floor
   with the boss at real time, the hero frame at 1x. Write the round's defect list in the kit's rounds log (one line a defect,
   in words: the one-word material read (A1), the strike by its temporal character (L1), the floor light (L2), the bolt colour (L3), the tail (L4),
   a boss attack short of its telegraph (L6), a sustained FX that blinks (L7), a ground hit that sprays like fireworks (L8), gaps, flat
   patches, clipping), fix the worst one, go again. After 3 rounds in one direction (sooner if the list is empty and pregate PASSes),
   STOP: send the board plus an in-game clip (`bash tools/preview.sh --quick ...`) with the open list to the director/owner, and
   only start more rounds on a new direction. Evidence: the 청룡 pillar r00-r50 with an in-game clip each round: inside one direction
   rounds went "same" after ~3 (r08-r10, r12, r22-r26, r40-r41); every big gain came from a direction change (r11 rim, r13 canvas,
   r14 no blink, r29 ceaseless strikes, r35 pits left on the floor). v1-v3 stopped at 2 passes with visible defects; v4's 6 rounds
   added little after the 3rd.
   - **L7 sustained or travelling FX never blink** (owner: "너무 반짝반짝 거려서 눈아프다"): keep the whole effect's brightness about
     steady frame to frame (big jumps < 3/s, light cv about 0.1 or less); life comes from changing shape (a stable trunk that
     wobbles 1-2 px, strands redrawn, overlapping new bolts falling, pulses travelling, crawling sparks), never from on/off
     (`docs/design/art/fx-reference-lightning.md` §2, §8.7: sustained packs vary their total light by under 5 %). For lightning the `strike` gate measures it
     (L1, v4.2.1: cv <= 0.3 and big jumps < 12/s, after the owner picked r59 at cv 0.12 / 7.7/s over the flatter r62: falling
     strikes may lift the light, the whole effect may never strobe); for other sustained FX the 3/s and cv 0.1 aim stays an author
     rule.
   - **L8 a hit into the ground follows its matter** (owner: "불꽃놀이 폭죽처럼 보여. 번개가 땅에 박히면 큰 충격"; v4.2 for lightning:
     "뭉게구름이아니라 빛이 모여야지 번개가 실제로 땅에 떨어지면 어떻게되는지 생각해봐"). A radial spray of dying light flecks reads as
     fireworks for every kind. **Lightning** (light into the ground, real physics): the light GATHERS into a white-hot attachment
     point that lights a pool on the floor (a flat flare 3-4x wider than tall for 1-2 frames), Lichtenberg-like surface arcs
     crawl out along the floor to the telegraph rim in the bolt's own ramp, a few molten specks, and a scorch / fulgurite scar left
     at its world spot that cools for 0.3-0.7 s (`docs/design/art/fx-reference-lightning.md` §4, §8.9, §8.12); no smoke or dust cumulus, no thrown chunks.
     **Matter impacts** (a hammer, a falling rock, a slam): a 1-2 frame contact slam, then a floor-plane shockwave of dust and stone
     to the telegraph rim with a lit leading edge, cracks into the stone, a few heavy chunks that fall back, a dust puff that
     settles. Pits and scorch stay at their world spot, not riding a moving hitbox. Author rule (no gate: a lit smoke bank shares
     L and chroma with white-blue light, so a matter-share measure could not tell r54-r56's smoke from r34's stone chips).
3. One director board: `board.side(name, frames, holds, out)` (pre-D | current D | new at 3x, real time; `kept=True` for a sheet
   left as it is). The owner sees a GIF on request. **Every redo goes on a board again** before it is installed (B3: 6 redos were
   installed without the director's look).
   Gate rules (docs/standards/fx.md 7.2): every sheet is judged (`python tools/fx_qa/check.py --all`, stem-only baseline
   `data/fx_qa_baseline.txt`; a new FAIL or a longer baseline fails, shrink with `--shrink`; while drafting `--changed`); a sheet with no
   holds row fails fps (`exempt NAME fps` only when code picks the frames); `impact_ref` holds approved sheets only (the `_gs` fork,
   fx_meteor3 r2, the 11-17 kits), every other shipped sheet is judged old-vs-new by `compare.py`; `impact_floor` = mass and silhouette
   >= 0.9x shipped (`compare.py`); `impact_tint` marks a runtime-tinted sheet (skips the chroma/fw floor).
4. After the go, add the rows pregate named, with the go's date and the reason, then land with the full verify.
5. The kit's INDEX.tsv carries, per sheet, `skill` (the version tag), `first_look` (GO / REDO / KEEP-D, the director's first
   board) and `rounds` (renders and FAIL runs from `python tools/fx_skillctl/pregate.py --rounds <kit out dir>`, board rounds).
   The next review point reads these, not memory (v3 review: rounds were countable for 2 of 7 kits).
- **Keep D is a finished state.** When the new sheet does not beat the current D on mass or material by eye, keep D (`kept=True`)
  and spend no more rounds on it: a director-thickened D beat a thinner redraw (세계수 crown x6); kept after a redraw: 현무 4,
  청룡 tail 2, 천마 2.
- Frozen, advisory only: the template tool (`tools/fx_d` artpart / templates) and the LLM judges (onepass / judge). `check.py`
  and `compare.py` are not advisory: verify enforces both.

**Material first (A1; ~25 of the ~37 director rejections of the rollout were material misreads).** A material reads from its
parts, each lit on its own, never from one smooth gradient over a mass or from a texture field alone. Before the board look at the
hero frame at 1x and name the material in one word; if the word is rock, plastic, sausage, bar, brick, popcorn, crystal, banana or
camouflage, change the construction, not the colours.
- Soft masses (cloud, smoke, spore, mist, steam): many small lobes (3-10 px), sizes mixed with one dominant, each lit on its own
  (crest upper left, the gap under it a step darker), a scalloped silhouette by construction; never equal rimmed lobes in rows
  (cobbles, bricks, popcorn). Evidence: 청룡 cloud 9 REDO at the first board + tail x2 kept as D over 7 rounds (rock, plastic slug,
  popcorn), fixed by `_az.lobes`; 늑대 uniform lobes read as cobblestone.
