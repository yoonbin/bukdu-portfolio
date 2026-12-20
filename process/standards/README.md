# 개발 표준 (입구)

오너 2026-11-16: "코딩할떄는 모두가 같은 가이드라인을 통해 코딩규칙을 준수하면서 코딩하게 해줘. 일관성이 중요하니까 각기 다른방식으로 맘대로 개발하면 하나의 결과물이지만 뒤죽박죽 따로놀거아냐. 로직도마찬가지고 도트나 이펙트 그래픽적인 시각요소도 하나처럼 일관성있게 움직여야해."

이 폴더가 "이 게임을 만드는 한 가지 방식"의 단일 원본이다. 모든 세션, 레인, 에이전트가 따른다. CLAUDE.md, 스킬, 설계 문서는 규칙을 다시 쓰지 않고 여기를 가리킨다. 설계서: `docs/plans/2026-11-16-dev-standards.md`.

## 1. 한 장 요약

1. **규칙은 core/, 그리기는 src/.** 상태와 규칙은 엔진 없이 `core/`에, 그리기·입력·화면·시험은 `src/`에 둔다 (CODE-01).
2. **연결하고 박지 않는다.** 숫자·이름·그림·글은 주인 한 곳(데이터 파일, lore, 이름 붙은 상수 블록)에서 읽는다. 하나의 마스터 정의가 동작과 설명을 함께 먹인다 (CODE-05, CODE-06).
3. **한 길로 흐른다.** 시간은 `Session.Dt`, 피해는 `ApplyHit`, 난수는 시드, 알림은 정해진 통로 하나 (LOGIC-01, 04, 05, 06).
4. **데이터 문법은 하나.** `키 값` 줄, `#` 머리 주석에 읽는 코드, `ko | en` 쌍, 이름은 `{@id}`, 오류는 `파일:줄` (DATA-02~05).
5. **도트는 한 밀도.** 1 art px = 4 screen px, 커지면 픽셀 수가 늘지 픽셀이 커지지 않는다. 재질 램프, 가장 어두운 단계 외곽선, 알파 0/255 (VIS-01~12).
6. **움직임은 한 박자 체계.** 예비 → 타격 → 맞힌 자세 → 회복, 타이밍은 데이터에, FX·소리·흔들림은 몸 프레임에 맞춘다 (VIS-27~29).
7. **FX는 몸을 따른다.** 몸의 밀도와 램프, 몸 둘레는 몸 크기의 1.5배까지, 공격마다 자기 FX 시트, 큰 기술은 크게 (VIS-30~37).
8. **예고는 공격 순서대로, 안전 자리는 칠하지 않는다** (VIS-38~41).
9. **글은 voice-guide 하나.** 그림이 먼저, 말풍선 25자, 오리와 보스는 말하지 않는다 (TXT-01~08).
10. **보여 주고 검사한다.** 바꾼 것은 숨김 미리보기 PNG로 보이고, 착지 전에 `bash tools/standards/check.sh`를 통과한다.

## 2. 문서

| 문서 | 규칙 | 다루는 것 |
|---|---|---|
| [code.md](code.md) | CODE-01~15 | 파일 배치, partial 구조, 이름, 머리 주석, 연결·마스터 구조, 데이터 읽기, 오류·로그, 저장·enum 순서, ns21, 핫 루프, 시험 등록, Loc |
| [logic.md](logic.md) | LOGIC-01~09 | 시간·단위, 상태 기계, 피해 한 길, 난수, 알림, 보스 패턴 표, 예고 모양 공유, 진행 저장 위치 |
| [data.md](data.md) | DATA-01~08 | 데이터 종류별 주인 파일, 머리 주석, 줄 문법, ko\|en, lore 토큰, 새 파일 등록, 단위, 연출 표 |
| [visual.md](visual.md) | VIS-01~51 | 격자·밀도, 색·셰이딩, 빛, 맵(51 걷는 대지), 캐릭터·NPC, 보스, 애니메이션 타이밍, FX, 예고, UI 그림(50 스킬 아이콘), 시트·미리보기·측정. 12절 대조표 |
| [fx.md](fx.md) | FX-01~14 | FX 품질 판정: 정체성(원형 `data/fx_archetypes.txt`), 존재감, 재질, 깨끗한 형태, 초점, 변주, 박자, D 양식, 실행 계약, 가족, 위계, 절제 범위, 의도 계약, 선언=그려짐. 대조표 fx_coverage.tsv |
| [audio.md](audio.md) | AUD-01~08 | 합성 경로, 음량, 이름, 겹침, 소리가 필요한 때, 테스트 음소거, 결정적 출력 |
| [writing.md](writing.md) | TXT-01~08 | voice-guide 입구 |
| [exceptions.md](exceptions.md) | - | 표준과 다르게 하는 경우의 기록 |

## 3. 작업 종류별로 읽을 것

| 작업 | 읽을 절 | 같이 볼 것 |
|---|---|---|
| 게임 규칙·시스템 코드 | code, logic, data | `docs/design/hardcode-audit.md` |
| 화면 UI | code, visual 10절, writing | sb-ui |
| 보스 패턴·전투 | logic, visual 6·7·8·9절 | pattern-ledger, gimmick-ledger, perf gate |
| 캐릭터·적·NPC 그림 | visual 1·2·5·7절 | sb-art |
| FX·스킬 이펙트 | visual 1·2·7·8절, fx 전체 | fx-rulings, fx-size-audit, sb-art |
| 맵·타일·소품 | visual 1~4절, data | sb-world |
| 데이터·콘텐츠 | data, logic 9절, writing | sb-content, 콘텐츠 장부 |
| 소리·음악 | audio | sb-audio |
| 글·대사·번역 | writing | voice-guide |
| 도구·빌드 | code | sb-build |

## 4. 완료 체크리스트 (모든 레인이 보고에 붙인다)

- [ ] 읽은 표준 절을 적었다.
- [ ] 새 숫자·이름·그림·글은 주인 한 곳에서 읽는다. 같은 값을 두 곳에 적지 않았다.
- [ ] 같은 기능의 다른 레인과 계약(데이터 형식, 이름, 좌표의 원본)을 맞췄다. 다른 레인 소유 파일을 고치지 않았다.
- [ ] core/에 그리기가 없고, 새 파일 이름·머리 주석이 표준대로다.
- [ ] 새 시험은 FullSuite와 `--<영역>-only`, `data/deploy_areas.txt`에 등록했다.
- [ ] 그림은 표준 밀도·램프·외곽선이고, 측정 관문(visual 11절)을 통과했다. 미리보기 PNG 경로를 적었다.
- [ ] 화면 글은 Loc·lore 토큰이고 voice-guide를 지킨다.
- [ ] `bash tools/standards/check.sh` 통과. 예외가 있으면 exceptions.md에 적었다.
- [ ] 바뀐 기능 때문에 죽은 코드를 지웠다.

## 5. 검사기

```bash
bash tools/standards/check.sh                  # 이 브랜치가 origin/main 이후 바꾼 줄만 (verify가 돌린다)
bash tools/standards/check.sh --base <ref>     # 기준 바꾸기
bash tools/standards/check.sh --all            # 저장소 전체 (기준선 밖 위반만 실패)
bash tools/standards/check.sh --selftest       # 각 규칙이 나쁜 예에 걸리고 좋은 예를 통과하는지
```

- 검사기: `tools/standards/check_code.py`(CODE·LOGIC), `check_data.py`(DATA), `check_art.py`(VIS). 출력은 `규칙 경로:줄 내용`이다.
- 기준선 `tools/standards/baseline_<영역>.txt`: 표준을 세운 날(origin/main 55b37a5) 이미 있던 위반이다. 규칙·파일·내용으로 맞추므로 줄이 밀려도 맞는다. 기준선은 줄기만 한다. 그 코드를 만지는 레인이 고치고 줄을 지운다. 손으로 늘리지 않는다.
- 일부러 어긴 한 줄은 그 줄 주석에 `std-ok: <규칙> <이유>`를 쓰고, 같은 커밋에서 exceptions.md에 적는다.
- 기계로 잡기 어려운 규칙(문서에 "리뷰")은 레인 보고의 체크리스트와 메인 세션 검수가 본다.

## 6. 표준을 바꿀 때

- 규칙을 더하거나 바꾸는 일은 메인 세션이 한다. 오너 결정은 원문을 인용하고, 날짜를 적는다.
- 같은 규칙에 예외가 셋 이상 쌓이면 규칙을 다시 본다.
- 규칙을 바꾸면 해당 검사기와 `--selftest` 예, 이 README의 요약을 같은 커밋에서 고친다.
