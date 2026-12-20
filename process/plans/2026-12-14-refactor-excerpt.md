> 발췌: 설계서 `docs/plans/2026-12-14-refactor.md`의 머리말과 4절(역할 배분)만 옮겼다. 로컬 경로는 뺐다.

# 전체 리팩터링: 안 쓰는 것과 쓰레기를 걷어 내고 가볍게

- 작성일: 2026-12-14
- 상태: 진행
- 승인: 메인 세션 위임 (사용자 허락 2026-12-11 "나한테 질문하지말고 너가 판단해서 하고 실제 개발작업은 서브에이전트에게 추론수준 중간으로 지시해", 2026-12-14 "리펙터링 단계별로 어떻게 진행할지 큰틀, 세부단계, 역할배분, 세워서 마무리까지 순차적으로 다 진행하고 나서 마지막에 검증 및 main반영 해")
- 레인: lane/refactor (전용 worktree)
- 되돌림 지점: 태그 `pre-refactor-20261214`

## 4. 역할 배분
| 단계 | 담당 | 모델·강도 | 주요 파일 |
|---|---|---|---|
| R0 기준 실측 | 메인 세션 | - | 측정만 |
| R1 배포본 다이어트 | 서브에이전트 A | 기본(상속)·medium | `game/Game.csproj`, `src/Program.cs`, unity 빌드 목록, `src/Gfx.cs` |
| R2 죽은 내용 걷기 | 서브에이전트 B | 기본·medium | 왕좌·레이드·장소 종류·원정 나누기·FxV8 관련 core/src/data/assets/시험 |
| R3 겹치는 길 하나로 | 서브에이전트 C | 기본·medium | `core/World/PlanetLife.cs`, `CampSpoils.cs`, `Strongholds.cs`와 요새 파일, `core/BossFx.cs` |
| R4 큰 파일 나누기·사전 이전 | 서브에이전트 D | 기본·medium | `core/Loc.cs`→`data/loc/`, `src/SelfTest.cs`, `core/FloorGen.cs` |
| R5 시작·메모리 | 서브에이전트 E | 기본·medium | `src/Audio.cs`, `src/BrawlerGame.cs`, `src/Sprites.cs`, `core/Combat.cs` |
| R6 저장소 쓰레기 | 서브에이전트 F | sonnet·low | tools/art_src, assets/preview_art_*, 참조 확인 |
| R7 최종 검증·main 반영 | 메인 세션 | - | verify, 스모크, 자동 플레이, 플레이어 빌드 크기, land |
- 검수: 단계마다 메인 세션이 diff 통계, 지운 것 목록, 시험 결과를 읽고 판단한다. 별도 검수 에이전트는 R7 앞에 한 번만 둔다(전체 diff 독립 검토).
