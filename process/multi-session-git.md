> 발췌: 마지막 절(그때의 세션별 담당 표)과 로컬 경로를 뺐다.

# 여러 세션이 함께 작업할 때의 Git 규칙

메인 세션이 여러 개(지금 3개) 동시에 돌고, 세션이 바뀌어 이어받기도 한다. 이 문서는 서로의 작업을 덮거나 되돌리지 않기 위한 규칙이다. 사용자 지시 2026-11-11: "Git을 적극 활용해서 여러 세션에서 나눠서 작업하더라도, 이어받아서 작업하더라도 충돌 안 나고 롤백 안 당하게".

## 1. 기본 원칙

1. **작업 트리 하나에 세션 하나.** 남의 작업 트리에서는 읽기만 한다. 파일 수정, `checkout`, `restore`, `reset`, `stash`, `clean`, 빌드 출력 쓰기를 하지 않는다.
2. **main 체크아웃은 한 세션만 쓴다.** 다른 세션은 자기 통합 브랜치 `integ/<주제>`와 작업 트리를 만들어 거기서 합치고 검증한다.
3. **main은 앞으로만 간다.** 강제 푸시, main의 `reset --hard`, 푸시한 커밋의 amend는 쓰지 않는다. 잘못 들어간 변경은 `git revert`로 되돌리는 새 커밋을 만든다.
4. **충돌은 올리는 쪽이 자기 브랜치에서 푼다.** 양쪽 기능을 모두 살린다. 파일을 한쪽 버전으로 통째로 덮지 않는다(`checkout --ours/--theirs`, `-X ours/theirs` 금지).
5. **자주 커밋하고, 통합 브랜치는 origin에 백업한다.** 재부팅이나 사용량 한도로 세션이 끊겨도 커밋과 브랜치는 남는다. 커밋하지 않은 파일만 사라질 수 있다.

## 2. 도구 (`tools/git/`)

| 명령 | 하는 일 |
|---|---|
| `bash tools/git/install.sh` | 보호 훅과 공용 설정을 설치한다. 공용 `.git`에 들어가므로 모든 작업 트리에 한 번에 적용된다. 훅을 고치면 다시 실행한다 |
| `bash tools/git/lane.sh new <폴더> <브랜치> [기준] --note "담당 / 범위"` | 레인(작업 트리 + 브랜치)을 만들고 담당을 적는다. 같은 이름의 브랜치가 있으면 멈추고 담당을 알려 준다 |
| `bash tools/git/lane.sh take <브랜치> --note "담당 / 범위"` | 있는 레인을 이어받을 때 담당을 고쳐 적는다 |
| `bash tools/git/lane.sh who [시간]` | 최근 N시간(기본 24) 안에 커밋된 레인, 커밋 안 된 파일 수, 담당 메모를 보여 준다 |
| `bash tools/git/lane.sh sync` | 지금 브랜치에 origin/main을 병합한다(rebase하지 않는다) |
| `bash tools/git/lane.sh save` | 지금 브랜치를 origin에 백업한다 |
| `bash tools/git/land.sh --verify "<검증 명령>"` | 지금 브랜치를 main에 반영한다. 아래 4절. 반영하면 이 브랜치의 파일 클레임을 놓는다 |
| `bash tools/git/claim.sh take/check/release/who/gc` | 파일 클레임(체크아웃). 아래 7절 |

담당 메모는 `git config branch.<이름>.description`에 들어간다. 공용 `.git/config`라서 모든 세션이 바로 본다.

## 3. 보호 훅이 막는 것

| 훅 | 막는 동작 | 허용하는 동작 |
|---|---|---|
| `reference-transaction` | 로컬 main 삭제. main을 기존 커밋이 빠지는 쪽으로 옮기기(`reset --hard <옛 커밋>`, `branch -f`, `update-ref`, 푸시한 커밋 amend) | 새 커밋, 병합, 빨리 감기, 진행 중인 rebase, 아직 푸시하지 않은 끝 커밋의 amend |
| `pre-push` | 원격 main 삭제. 원격 main의 커밋을 지우는 푸시(강제 푸시, 받지 않은 커밋이 있는 상태의 푸시) | 빨리 감기 푸시, main이 아닌 브랜치의 모든 푸시 |
| `pre-commit` | `sb.claims=enforce`일 때 다른 브랜치가 클레임한 파일을 바꾸는 커밋(아래 7절) | 그 밖의 모든 커밋. 아무도 안 가진 스테이징 파일은 이 브랜치 몫으로 클레임한다 |

- 막히면 메시지가 고치는 방법을 알려 준다. 대부분 `git fetch origin` 뒤 `git merge origin/main`이다.
- 우회(`SB_ALLOW_REWRITE=1`)는 사용자가 말로 허락했을 때만 쓴다.
- 시험(2026-11-11, 임시 저장소): 훅 25개 시나리오(커밋, amend, reset, branch -f, update-ref, 삭제, 강제 푸시, 오래된 푸시, 병합·rebase 받기, 우회)와 반영 도구 8개 시나리오(검증 없음·실패, 문서 전용 거부, main 체크아웃과 겹침, 시험 실행, 반영, 빨리 감기로 받기, 경합 뒤 재병합) 통과.

## 4. main에 반영하는 절차

`bash tools/git/land.sh --verify "<검증 명령>"` 한 줄이다. 순서는 다음과 같다.

1. origin/main을 지금 브랜치로 병합한다. 충돌은 여기서 푼다. 로컬 main에만 있는(아직 푸시 안 된) 다른 세션의 커밋은 가져오지 않는다. 검증하고 올리는 일은 그 세션 몫이다.
2. 검증 명령을 돌린다(빌드 경고 0, selftest, check_loc, check_glyphs). 실패하면 올리지 않는다. 문서만 바꿨으면 `--no-verify-docs-only`.
3. 지워지는 파일을 보여 준다. 의도한 삭제인지 본다.
4. main 체크아웃에 커밋 안 된 같은 파일이 있으면 멈춘다(그 세션이 받을 때 막히기 때문).
5. origin main에 빨리 감기로 푸시한다. 그 사이 다른 세션이 먼저 올렸으면 1부터 다시 한다(세 번까지).

main 체크아웃을 쓰는 세션은 푸시가 거부되면 `git pull`(병합, `pull.rebase=false`로 설정됨)로 받고 다시 푸시한다. `land.sh`를 main에서 실행해도 같은 일을 한다.

## 5. 이어받을 때

1. `bash tools/git/lane.sh who 48`로 살아 있는 레인, 담당, 레인별 파일 클레임을 본다. `dirty`가 0이 아니고 파일 시각이 최근이면 다른 세션이나 에이전트가 쓰는 중이다. 그 작업 트리는 건드리지 않는다.
2. 멈춘 레인을 이어받으면 `lane.sh take`로 담당을 고쳐 적고, 남아 있는 미커밋 파일은 먼저 `wip:` 커밋으로 묶는다(지우지 않는다).
3. 설계서(`docs/plans/`)의 마지막 진행 기록에 누가 무엇을 이어받았는지 한 줄 남긴다.
4. 같은 레인을 두 세션이 동시에 잇지 않는다. 담당이 겹치면 사용자에게 묻는다.

## 6. 충돌을 줄이는 습관

- 여러 레인이 줄을 덧붙이는 파일은 `.gitattributes`에서 `merge=union`이다: `src/Loc.cs`, `core/Loc.cs`, `assets/sprites/manifest.txt`(같은 이름이 두 번 들어가면 자체 검사가 잡는다). 새로 그런 파일이 생기면 추가한다.
- 검사는 새 static 메서드로 더한다. 큰 파일의 기존 블록을 재배치하지 않는다.
- 같은 핵심 파일(`BrawlerGame.cs`, `Combat.cs`, `Enemies.cs`, `Gatekeepers.cs`, 렌더링)을 고치는 레인은 한 세션 안에서 차례로 돌리고, 다른 세션과 겹치면 먼저 끝난 쪽이 반영한 뒤 나머지가 `lane.sh sync`로 받는다.
- 긴 레인은 하루에 한 번 이상 `lane.sh sync`로 main을 받는다. 오래된 기준에서 한꺼번에 합치면 충돌이 커진다.
- `rerere`가 켜져 있어 한 번 푼 충돌은 다음에 자동으로 같은 방식으로 풀린다.
- 무거운 작업(빌드, 굽기, 게임 실행) 잠금 폴더는 세션끼리 같아야 한다: `git config sb.lockdir`에 적힌 폴더의 `heavy.lock`, `heavy2.lock`, `heavy3.lock`과 `loadguard.log`를 쓴다.

## 7. 파일 클레임 (체크아웃 방식)

사용자 지시 2026-11-12: "이 세션에서 A파일을 수정해야 하는데 다른세션에서 A파일을 수정하고 있으면 다른세션에 A파일에 이세션에서 구현해야하는 내용도 같이 작업해달라고 넘기는거지."

**왜 git만으로는 안 되나.** git에는 중앙의 배타적 체크아웃이 없다. 브랜치는 각자 고치고 합칠 때 줄 단위로 병합한다. 다른 줄이면 저절로 합쳐지지만 같은 줄을 서로 다르게 고치면 충돌이 나고, 줄은 안 겹쳐도 뜻이 엇갈리는 변경은 조용히 합쳐진다. Git LFS의 `git lfs lock`이 잠금을 주지만 LFS로 관리하는 파일에만, 잠금을 지원하는 서버에서만 된다. 그래서 공용 잠금 폴더(`git config sb.lockdir`)에 클레임을 두고, 남이 가진 파일의 변경은 그 주인에게 넘긴다.

**규칙.** 다른 레인이 가진 파일을 고쳐야 하면 직접 고치지 않는다. 그 세션(또는 그 레인을 가진 메인 세션)에 SendMessage로 "이 파일에 이 변경도 함께 해 달라"고 넘긴다. 주인은 `claim.sh who <파일>`과 막힐 때 나오는 메시지(브랜치, 작업 트리, 세션 id, 시각, 메모, 레인 담당)로 안다.

| 명령 | 하는 일 |
|---|---|
| `claim.sh take <파일...> [--note "..."]` | 이 작업 트리의 브랜치 몫으로 클레임한다. 다른 브랜치가 가졌으면 주인을 보여 주고 종료 코드 3 |
| `claim.sh check <파일...>` | 비었거나 내 것이면 0, 남의 것이면 3과 넘기는 방법 |
| `claim.sh release [파일...]` | 내 클레임을 놓는다(기본: 이 브랜치 전부). 남의 클레임은 놓지 않는다 |
| `claim.sh who [파일...\|--all]` | 클레임 목록(경로, 브랜치, 작업 트리, 세션, 시각, 메모). 인자 없으면 이 브랜치 것 |
| `claim.sh gc [--dry]` | 브랜치나 작업 트리가 없어졌거나, origin/main에 반영됐고 그 파일에 커밋 안 된 변경이 없거나, 24시간 넘게 그 브랜치에 그 파일을 건드린 커밋이 없는 클레임을 지운다 |

- **자동 클레임.** Claude Code 훅(`.claude/settings.json`의 PreToolUse, `tools/git/claim_hook.py`)이 Edit·Write·NotebookEdit 전에, `pre-commit` 훅이 커밋할 때 아무도 안 가진 파일을 그 브랜치 몫으로 잡는다. git이 무시하는 파일과 저장소 밖 파일은 잡지 않는다.
- **놓기.** `land.sh`가 반영에 성공하면 그 브랜치의 클레임을 놓는다(커밋 안 된 변경이 남은 파일은 유지). main 체크아웃처럼 `land.sh`를 안 쓰는 쪽은 `gc`가 반영된 뒤 지운다. 막힐 때도 주인이 죽은 클레임(작업 트리 없음, 반영됨, 24시간 넘음)이면 그 자리에서 지우고 통과시킨다.
- **모드.** `git config sb.claims warn|enforce|off`, 기본 `warn`(메시지만 보이고 통과). `enforce`면 Claude 훅이 편집을 막고(종료 코드 2), `pre-commit`이 커밋을 막는다. 환경 변수 `SB_CLAIMS=off|warn|enforce`가 설정보다 앞선다. 훅은 내부 오류가 나면 언제나 통과시킨다.
- **경로.** 저장소 기준 상대 경로, `/` 구분, 대소문자 무시. 클레임 하나가 `<lockdir>/claims/<경로 해시>.claim` 파일 하나다(완성된 임시 파일의 하드 링크로 원자적으로 만든다).
- **설치.** `bash tools/git/install.sh`(pre-commit 포함). Claude 훅은 저장소 체크아웃을 프로젝트 폴더로 연 세션에만 걸린다.
- **한계.** 파일 단위다(같은 파일의 다른 함수도 막힌다). `git checkout`, 셸 리다이렉트, 스크립트가 쓰는 파일은 훅이 못 본다. 커밋 시점의 `pre-commit`이 마지막 그물이다. 클레임은 협조 규칙이다: `SB_CLAIMS=off`와 `--no-verify`로 우회할 수 있으니 사용자가 말로 허락했을 때만 쓴다.
- 시험: `bash tools/git/claim_test.sh`(임시 저장소, 72개 항목: take/check/release/who/gc, pre-commit 거부·경고·자동 클레임, Claude 훅 차단·허용·실패 시 통과, land.sh 해제, lane.sh who 표시).

- 주인 단위(2026-11-12, 다른 세션 제안을 오너가 수용): 한 메인 세션이 띄운 레인들은 한 주인이다. 클레임에 세션 id와 호스트 세션 id가 남고, 같은 세션(또는 같은 호스트 세션)의 다른 브랜치는 서로 막지 않는다. 그 레인들끼리의 겹침은 그 세션의 land.sh 병합이 양쪽을 살려 푼다.
- 공용 등록부는 클레임하지 않는다: 레인이 줄만 더하는 파일(`assets/sprites/manifest.txt`, `data/boss_fx.txt`, `data/skill_fx.txt`, `core/Loc.cs`, `src/SelfTest.cs`, `SlateBrawler.csproj`, `docs/design/*ledger*.md`, `docs/design/fx-needs-art.md`, `docs/plans/*.md`). 더할 것은 `git config sb.claims.shared "glob ..."`.
