# 북두 (SlateBrawler) 작업 기록

## 무엇인가

북두(개발명 SlateBrawler)는 2026-11-03에 시작한 C# 2D 액션 게임입니다.
코드를 직접 짜지 않고 AI 에이전트에게 지시해서 만들었습니다(바이브 코딩). 남아 있는 세션 기록에서 센 지시는 약 1,100건입니다.
게임은 아직 완성하지 못했습니다. 만들다 보니 방향이 오픈월드 RPG로 바뀌었고 아트에서 막혔습니다.
이 저장소는 게임 전체가 아니라, 제가 어떤 방식으로 지시했는지 보여 주는 파일만 골라 담았습니다.

## 어떻게 만들었나

### 1. 팀을 나눠 병렬로 일하게 했습니다

도트, UI, 음악, 밸런스, 프로그래밍, QA처럼 역할별 팀을 두고, 메인 세션은 디렉터로서 요청을 나눠 각 팀에 동시에 맡기게 했습니다.
팀마다 지켜야 할 규칙은 역할 스킬 문서로 따로 두었습니다.

- 디렉터 역할: [process/teams/sb-director-excerpt.md](process/teams/sb-director-excerpt.md), 지시서 양식: [process/teams/brief-template.md](process/teams/brief-template.md)
- 팀 스킬 예: [도트](process/teams/sb-art.md), [음악](process/teams/sb-audio.md), [밸런스](process/teams/sb-balance.md), [통합](process/teams/sb-integrate.md)
- 단계별 역할 배분 예: [process/plans/2026-12-14-refactor-excerpt.md](process/plans/2026-12-14-refactor-excerpt.md)

### 2. 사고가 날 때마다 운영 규칙을 더했습니다

- 에이전트 부하로 PC가 꺼진 뒤: 무거운 작업(빌드, 게임 실행)을 동시에 몇 개까지만 돌리고 남은 메모리를 확인하게 했습니다. [tools/heavy.sh](tools/heavy.sh)
- 사용량 한도에 걸린 뒤: 작업이 끊겨도 다른 세션이 git만 보고 이어받을 수 있게 인계 노트를 남기게 했습니다. [process/handoff/2026-11-16-fx-d-system.md](process/handoff/2026-11-16-fx-d-system.md)
- 여러 세션이 서로의 작업을 덮은 뒤: 작업마다 git worktree를 따로 쓰고, 정해진 스크립트로만 main에 합치게 했습니다. [tools/git/lane.sh](tools/git/lane.sh), [tools/git/land.sh](tools/git/land.sh), [tools/git/claim.sh](tools/git/claim.sh), [process/multi-session-git.md](process/multi-session-git.md)
- 위 규칙이 들어간 프로젝트 지침: [process/CLAUDE-excerpt.md](process/CLAUDE-excerpt.md)

### 3. 공통 표준과 검사 프로그램을 두게 했습니다

에이전트마다 다르게 만들지 않도록 코드, 데이터, 그림, 이펙트의 표준 문서를 하나로 두고, 합치기 전에 검사 프로그램을 돌리게 했습니다.
검사기가 잘못 막는 경우(오탐)는 예외 기록이나 사례 목록에 남겨 바로잡게 했습니다.
검사 규칙의 내용과 코드는 AI가 만들었습니다.

- 표준: [process/standards/README.md](process/standards/README.md), [process/standards/fx.md](process/standards/fx.md)
- 검사기: [tools/standards/check.sh](tools/standards/check.sh), [tools/standards/check_code.py](tools/standards/check_code.py), 이펙트 검사 [tools/fx_qa/check.py](tools/fx_qa/check.py)
- 오탐을 바로잡는 곳: [process/standards/exceptions-excerpt.md](process/standards/exceptions-excerpt.md), [tools/fx_qa/judge/bank-excerpt.txt](tools/fx_qa/judge/bank-excerpt.txt)

### 4. 두 방법을 나란히 만들어 비교하고, 나빠지면 되돌리게 했습니다

- 이펙트를 전용 제작 도구(템플릿 프로그램)로 만드는 방법과 스킬 문서를 보고 에이전트가 직접 그리는 방법을 같은 세 장으로 만들어 비교했고, 도구 쪽 품질이 더 낮아 스킬 방식을 골랐습니다. 스킬은 버전을 붙여 올리고, 새 그림이 기존 것보다 못하면 기존 것을 유지했습니다. [process/plans/fx-rulings-excerpt.md](process/plans/fx-rulings-excerpt.md), [process/plans/2026-11-17-fx-reset.md](process/plans/2026-11-17-fx-reset.md), [process/teams/sb-pixelfx-excerpt.md](process/teams/sb-pixelfx-excerpt.md), [tools/fx_skillctl/side.py](tools/fx_skillctl/side.py)
- 12-20 창 궁극기 빛 효과 시험: 기존 이펙트와 빛 효과판을 같은 장면으로 찍어 검사 스크립트로 비교했습니다. 검사는 통과했지만 화면에서 알아보기 어려워 채택하지 않았고, 검사 기준을 고쳤습니다. [tools/glowfx/glow_qa.py](tools/glowfx/glow_qa.py), [tools/glowfx/qa_limits.txt](tools/glowfx/qa_limits.txt)

## 비교 화면

창 궁극기 빛 효과 시험. 왼쪽은 기존 픽셀 이펙트, 오른쪽은 처음 빛 효과로 바꾼 시험판입니다. 적이 빛에 묻히는 문제가 남아 게임에는 아직 넣지 않았습니다.

![창 궁극기: 기존 이펙트와 빛 효과 시험판](media/glow-compare.png)

게임 화면(전투):

![전투 화면](media/screenshot-fight.png)

## 한계

- 게임은 완성되지 않았습니다. 이 저장소에는 게임 전체 코드와 그림이 없습니다.
- 규칙, 검사기, 스크립트, 코드는 모두 AI 에이전트가 작성했습니다. 제가 한 일은 지시와 판단입니다.
- 일부 파일은 발췌본입니다. 발췌한 파일은 맨 위에 그렇다고 적었습니다.
- 스크립트는 원래 저장소 안에서 돌도록 만든 것이라 이 저장소만으로는 실행되지 않습니다. 개인 경로와 일부 변수 이름은 공개용으로 바꿨습니다.
- [code/](code/)에는 게임 코드 두 파일만 예시로 두었습니다(번역 사전 로더, 보스 패턴).
