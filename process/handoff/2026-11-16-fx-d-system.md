> 인계 노트 예시(원문). 로컬 경로만 `<wtroot>/`로 바꿨다.

# 인계: 스킬 FX D안 표준 시스템 (lane DS, 2026-11-16)

- 설계서(원본): `docs/plans/2026-11-16-fx-d-system.md` — 결정 D1~D13, 측정, 완료 조건, 진행 기록.
- 브랜치 `feat/fx-d-system`, 워크트리 `<wtroot>/fx-d-system`, 백업 `origin handoff/fx-d-system`.
- 결과물 폴더(커밋 안 함): `<wtroot>/out/fx-d-system/` — `kit`(대검 D, track), `kit_baked_nopp`(FD 동등 증명),
  `materials`(부품 미리보기), `templates`, `bases`(pixelfx 100), `demo`, `rt`(런타임 캡처), `qa`.

## 다시 시작하는 법
1. `git -C <wtroot>/fx-d-system log --oneline -5`, 설계서 §7 마지막 CP를 읽는다.
2. 빌드: `bash tools/fx_d/build.sh` (heavy 한 자리). 메테오 레인이 heavy에 있으면 기다린다(디렉터 2026-11-16).
3. 확인: `ST=--skillfx-only bash tools/integ/verify.sh`. 착지: `bash tools/git/land.sh --verify "bash tools/integ/verify.sh"`.

## 놓치기 쉬운 결정
- 출하 스킬 시트(`assets/sprites`)는 바꾸지 않는다: 오너가 메테오 먼저, 그다음 롤아웃(`build.sh --install`).
- `src/BrawlerGame.cs`는 lane/ashking-humanoid claim: 런타임 입구는 `src/Gfx.cs`.
- 레인 QA(`<wtroot>/fx-qa`)가 `tools/fx_qa/check.py`, 루브릭, `data/fx_qa.txt`의 주인: 부르기만 한다.
- FD의 새 재질 헬퍼가 나오면 `tools/fx_d/fx/_mat.js` 함수 몸만 바꾼다(호출부 그대로).
