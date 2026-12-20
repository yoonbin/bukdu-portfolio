# FX visual rubric (second stage, after `tools/fx_qa/check.py`)

What numbers cannot judge. Each line is a view of the one standard (docs/standards/fx.md, the `rule` column; fx.md 4): a
review cites the FX id, not the R id. Every line comes from an owner ruling; the ledger `docs/design/fx-rulings.md` maps each quote to its
line and check. Score each line 0-3 on the contact sheet and the GIFs (how: `tools/fx_qa/review_prompt.md`).

- 3: at the approved bar (the greatsword D kit, 2026-11-16).
- 2: a small flaw the owner would likely let pass.
- 1: a flaw the owner has already turned down.
- 0: a rejected pattern, plainly repeated.
- `null`: the line does not apply (e.g. R8 on a sheet with no fire).

| id | rule | look for | the owner's words |
|---|---|---|---|
| R1 | FX-01, FX-05 | At its peak frame it reads at once as this skill's attack: one clear shape, not dust or residue | "이펙트자체가 뭔가의 스킬 공격 같아보이지않았어" (11-16) |
| R2 | FX-08 | Flows frame to frame: no sparse holds, no jumps, eased motion | "스킬이펙트가 띄엄띄엄 나오는게 부자연스러워 ... 최소 24이상" (11-16) |
| R3 | FX-07 | Ends gradually (dither or ramp step-down) and lives while on screen (shimmer, wobble); nothing vanishes in one frame | "점차 사라지는 연출이라던가 일렁임? 프레임별로 자연스러운 연출" (11-16) |
| R4 | FX-08, FX-03 | Outline in its own darkest ramp step; flat steps with a ramp inside big areas; no flat disc or plate pasted on | "테두리가 다 검정색으로 해놨더라 그게 좀 별로였어" (11-16); meteor v1's pink disc, v2's cream plate |
| R5 | FX-08, FX-12 | Glow only if this skill's identity is light or energy; moving skills shed crisp flecks, no bloom on hits | "타격할때마다 빛이 퍼지는게 좀 과해 ... 날아갈때 빛이 흩날리는 정도" (11-16) |
| R6 | FX-08 | Detail at the D level: tapered rays, glints, layered smears, break-up; chunky density kept (1 art px = 4 screen px) | "B는 C에비해서 확실히 좀 더 투박한거같아" (11-16); "단순히 선이냐 도트냐의 문제는 아닌거같아" (11-15) |
| R7 | FX-03, FX-07 | Materials: rocks faceted with ramps; cracks with groove and lip; dust reads as dust, not stones; marks that stay keep their shape while they cool | "빛이나는 금과 식고난 금이 일치하지않잖아" (11-16) |
| R8 | FX-03, FX-07 | Flames: round lobes that wobble, broken edges, a hot core low, embers, upward flow (round-lobed pixel flames); not tall thin tongues, not solid lumps | "불꽃이 너무 길쭉해서 꼭 난초같아" (11-13); "너무 덩어리진 느낌" (11-14); "불꽃이나 바닥에 착륙하고난 모션이 아직 아쉽네" (11-16) |
| R9 | FX-07 | After the impact: debris arcs, bounces and settles; dust rolls out and eases; nothing glides or stops dead | "바닥에 착륙하고난 모션이 아직 아쉽네" (11-16) |
| R10 | FX-02, FX-11 | Size fits its class: ougi and ult big against the 16x17 duck, basic hits modest; ults escalate by planet | CLAUDE.md "Big moves look big"; "후반 보스로 갈수록 궁극기가 더 강하고 화려해야" (11-13) |
| R11 | FX-08 | Nothing cut by the frame edge | "C는 스킬이펙트가 더 잘리네" (11-16) |
| R12 | FX-05 | One readable blow, not a stack of layers, dust and clutter | "먼지랑 이거저거 중첩되서 그런가? 그래서 지저분하게" (11-16) |

Verdict: FAIL when any line scores 0 or 1, else PASS. Fix the single worst line first, then review again (at most 6 rounds,
`docs/design/fx-rulings.md` "Loop").
