---
name: sb-balance
description: 밸런스팀 - 개발용 밸런스 가드레일 확인과 최종 밸런스 조정에 사용한다. 최종 밸런스는 사용자 플레이 피드백을 받은 뒤에 한다.
---

> 표준(단일 원본): `docs/standards/README.md`와 logic.md, data.md. 이 스킬의 규칙과 표준이 다르면 표준을 따르고, 이 스킬을 고친다. 착지 전 `bash tools/standards/check.sh`.

# 밸런스팀 (sb-balance)

정책: 개발 중에는 `docs/design/balance-guardrails.md`의 가드레일만 지킨다. 최종 밸런스는 사용자가 마지막에 플레이하며 준 피드백으로 맞춘다. 긴 봇 전수 측정은 하지 않는다.

## 측정
- 빠른 측정: `--sim` 헤드리스 모드(분당 약 120판, 단일 스레드, 스스로 BelowNormal). `--seeds a-b` 지원. 스모크: `python tools/sim_smoke.py [exe] --seeds 1-8 --jobs 1` (가드레일 3장 표 + PASS/FAIL, 하나라도 FAIL이면 exit 1).
- 조합: Greatsword+Orb, Bow+Orb, Spear+Chain, Daggers+Bombs, Hammer+Shield, Staff+Orb, Staff+Chain (`--weapon`, `--offhand`).
- 빌드 폭: `--buildsim` (트리 상한).
- 성장 곡선: `python tools/sim_curve.py [exe] --seeds 1-16` (`--sim --mortal --runs 20`, 새 프로필에서 별 1~4가 켜진 판, 첫 각성, 판마다 승률·별·등급·은화). `--runs`에서 시간 초과(3600초)나 봇 막힘은 그 판만 포기하고 다음 판으로 간다(BrawlerGame.Finish).
- 별의 힘: `--stars N --skip none`이 문지기 N명을 쓰러뜨린 프로필로 시작한다. 전후 비교는 같은 exe 폴더를 복사해 `data/stars.txt` 값만 바꾼다.
- 바이너리는 scratchpad의 자기 폴더로 복사해서 돌린다(재빌드와 충돌 방지).

## 조정 원칙
- 상수를 바꾸면 그 옆 주석과 커밋 메시지에 측정 결과를 적는다.
- 규칙(그로기·공명·사거리)은 그대로 두고 수치를 바꾼다.
- 사용자 피드백 원문을 우선한다. 예: "너무 쉽다"(2026-11-05) → 적 압박 상향.
- 공통 규칙: `../sb-director/brief-template.md`

## 교훈
- 2026-11-06 창 띄운 autoplay로 조합 7종 × 24시드는 약 4시간 걸렸다. 그래서 정책을 바꿨다.
- 2026-11-06 round 3 기준 측정: 창+사슬 0%, 쌍단검+폭탄 37%.
- 2026-11-06 --sim 도입. 창 모드 대비 40~100배 빠르고 결과는 같은 시드에서 동일(mortal 2시드×2키트 확인). main 기준 전체 7.1%, 0% 조합 5개.
- 2026-11-06 월드 컷오버 측정(--sim, 7키트): 8시드 전체 7.1%·보스방 사망 59.6%·보스전 33초, 24시드 9/168 승(--rooms 8/168). 야영지는 방 공식보다 1마리 적다. 활 봇이 회피로 야영지 밖에 나가 리쉬가 반복되던 것(24시드 125회)은 봇이 길을 따라 돌아오게 해서 0회.
- 2026-11-06 봇 2판(feat/bot-auto, src/BotCombat.cs): 위협을 읽고 빈틈에만 때리는 봇으로 main(tree-v4) 7키트×24시드 전체 0.6% → 63.7%, 분당 피해 44.7 → 17.2, 사망 대부분이 보스방. 옛 봇 기준 밴드(5~40%, 보스방 60% 이하)는 새 봇에 맞지 않아 가드레일 3.1장에 제안을 적었다. 사망 원인은 sim_smoke의 'deaths by cause'로 본다. 봇이 맞던 원인 대부분은 공격 커밋(스윙 시작~판정 사이에 들어온 공격)이었다.
