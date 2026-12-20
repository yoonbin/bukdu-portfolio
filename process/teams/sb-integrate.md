---
name: sb-integrate
description: 통합·QA - 여러 브랜치를 main에 합치고 충돌을 풀고, 빌드·테스트·스크린샷으로 회귀를 검증하고 최신판을 배포할 때 사용한다.
---

> 표준(단일 원본): `docs/standards/README.md`와 README.md, code.md. 이 스킬의 규칙과 표준이 다르면 표준을 따르고, 이 스킬을 고친다. 착지 전 `bash tools/standards/check.sh`.

# 통합·QA (sb-integrate)

## 절차
1. 병합 전 `git diff --stat main...<branch>`로 딸려 오는 커밋이 없는지 본다.
2. main에서 `git merge --no-ff`. 충돌이 작으면 바로 풀고, 크면 `git merge --abort` 후 새 worktree(integ/<name>)에서 통합 에이전트가 푼다.
3. 충돌 원칙: 양쪽 기능을 모두 살린다. 제한끼리 겹치면 더 엄한 쪽이 이긴다(예: 정지 예산). 화면 문구는 text-cleanup 방침을 따른다.
4. 검증(전부 실행):
   - `dotnet build -c Release` 경고 0
   - `dotnet run -c Release --no-build -- --selftest` → all passed
   - `python tools/check_loc.py`, `python tools/check_glyphs.py` 누락 0
   - 화면이 바뀌면 음소거 `--autoplay --testkit --shots --seed N` 스크린샷을 직접 본다. 자동 실행(--autoplay/--sim/--selftest)은 창을 띄우지 않는 것이 기본이다(`--shots`·`--record`·`--perf` 모두 숨긴 채 동작). 창을 보여 주는 `--show`는 사용자가 허락할 때만 쓴다.
   - 그림만 바뀌면 같은 시드 종료 로그를 비교한다
5. main 반영은 `bash tools/git/land.sh --verify "bash tools/integ/verify.sh"`. 배포 = `bash tools/deploy.sh`(스킬 `sb-build`). 옛 `dotnet publish ... dist/최신판`은 MonoGame 시절 방식이라 쓰지 않는다.
6. 저장 버전이 오르면 배포 전에 사용자 저장을 `profile.v<N>-backup.json`으로 복사한다(읽기·복사만).

## 회귀 체크 포인트
- 마을 I/Tab 장비창, 타이틀 메뉴(성장 버튼 없음), 상점 구매·판매, 보스 등장·패턴·그로기·처치, 레이드 기믹, 보상 카드 화면, 데미지 숫자, 설정 화면(프레임 제한·번쩍임).
- 간헐 실패 테스트는 무시하지 않고 원인을 찾는다(예: 시드 없는 Random).

## 교훈
- 2026-11-06 같은 Loc 키 중복, 같은 이름 메서드 충돌(`Rise` → `Surface`)이 병합에서 자주 난다.
- 공통 규칙: `../sb-director/brief-template.md`
- 2026-11-06 병합 검증에서 빌드 오류가 나도 bin의 옛 실행 파일로 selftest가 통과해 보였다. 빌드 출력의 error 줄을 먼저 확인하고, 오류가 있으면 selftest 결과를 믿지 않는다.
- 2026-11-07 PC를 같이 쓰므로 자동 실행은 창을 절대 띄우지 않는다. `--autoplay`는 SDL 창을 숨긴 채 만들고 보여 주지 않는다(RunHidden). `--show`는 사용자가 허락할 때만. 처음 실행할 때는 PID의 창을 IsWindowVisible로 100ms마다 감시한다.
- 2026-11-11 단위 검사를 통과한 월드 콘텐츠도 화면에서 처음 보면 결함이 나온다(미터 %가 노드 하나에 안 움직임, 티어 보상이 발밑 동전뿐, 룬 상자가 돌 사이에 끼임, HUD 아이콘 중복). 새 상호작용 콘텐츠는 `bash tools/showcase.sh OUT "1 2 3 4"`로 행성마다 실제 입력 경로 스크린샷을 찍어 보고 병합한다. 스크립트 샷은 S.Shot 직후 한 스텝을 쉬어야(Snap) 다음 행동이 찍히지 않는다.
