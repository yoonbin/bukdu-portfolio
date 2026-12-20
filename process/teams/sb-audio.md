---
name: sb-audio
description: 음악팀 - 배경음, 효과음, 보스 페이즈 음악, 소리 설정 작업에 사용한다.
---

> 표준(단일 원본): `docs/standards/README.md`와 audio.md. 이 스킬의 규칙과 표준이 다르면 표준을 따르고, 이 스킬을 고친다. 착지 전 `bash tools/standards/check.sh`.

# 음악팀 (sb-audio)

## 먼저 읽기
- 코드: `src/Audio.cs`, `src/Settings.cs`, 효과음 파이프라인 `tools/sfx/sfxgen.py` + `tools/sfx/presets.py`
- 보스 음악 훅: `docs/design/boss-encounters.md` (페이즈별 트랙, 없으면 `boss`로 대체)

## 규칙
- 테스트·시연은 항상 음소거다(autoplay는 코드에서 강제 음소거). 소리를 확인할 때도 `SLATE_SOUND`를 켜지 않는다. 파형·길이·음량은 파일 분석으로 검증한다.
- 연사할 때 타격음 겹침에 상한을 둔다(귀 피로도 편의 규칙).
- 공통 규칙: `../sb-director/brief-template.md`

## 할 일
- 보스별·페이즈별 트랙(지금은 기존 `boss` 트랙으로 대체).

## 효과음 파이프라인 (2026-11-06)
- 효과음 원본은 `tools/sfx/presets.py`(id별 레이어 레시피)다. `python tools/sfx/sfxgen.py`가 `assets/sfx/<id>.wav`(22.05kHz 모노 16bit)를 만든다. 결정적이라 재생성해도 바이트가 같다(`--check`로 확인). `--only a,b`로 일부만, `--report 경로.md`로 길이·피크·RMS·스펙트럼 중심 표를 낸다.
- 게임은 wav가 있으면 `Audio.cs`의 절차 합성 레시피 대신 wav를 읽는다. wav만 있는 id도 재생된다. 절차 레시피만 있는 id는 `doll_*`뿐이며, 새 효과음 id는 presets에 추가하고 wav를 같이 커밋한다(selftest가 레시피마다 wav가 있는지 검사한다).
- 음량: 모든 id를 같은 게이트 RMS(`BASE_DB` -16dBFS) + id별 `lv`로 맞춘다. `data/sfx_mix.txt`(2026-11-22부터, 전에는 `BrawlerGame.SfxGain`)에 이미 있는 id는 lv=0으로 두고 그 표가 믹스를 정한다. 표에 없는 새 id는 기본 0.85로 재생되므로 presets의 `lv`가 상대 음량을 정한다.
- 연사 겹침: `Audio.Overlap`. 같은 소리는 45ms 안이면 버리고 120ms 안이면 60% 음량으로 낸다. `hit*`는 한 키, `step_*`도 한 키다. 새 소리군(연사되는 것)은 `OverlapKey`에 묶는다.
- 검증은 소리를 듣지 않고 분석으로 한다: `--report` 표(클리핑 0, 피크 -0.9dBFS 아래, 길이, 스펙트럼 중심), selftest(파일 헤더·길이·무음 시작/끝), 음소거 autoplay가 모든 id를 오류 없이 불러오는지.

## 교훈
- 2026-11-06: 루프 속 한 극짜리 sfxr 목소리는 얇다. 순간음(노이즈 10ms) + 몸통(피치 떨어지는 사인) + 꼬리(필터 노이즈·울림) 세 층으로 쌓고, 큰 소리는 짧은 에코를 얹는다.
- 2026-11-06: 피크 정규화는 소리마다 체감 음량이 들쭉날쭉하다. 게이트 RMS(피크의 10% 넘는 샘플)로 맞추고, 소프트 리미터로 피크 천장을 -1dBFS에 두며, 리미터가 깎은 만큼 이득을 다시 맞춘다(반복 보정).
- 2026-11-06: DC 제거는 가장자리 페이드 앞에서 한다. 뒤에 하면 첫 샘플이 0이 아니어서 클릭이 난다.
- 2026-11-06: 아직 연결되지 않은 id(보스별 roar/slam/breath, hit_<무기>, 발소리, ui_confirm/cancel/tab/error, telegraph_*, portal_*, forge_*, loot_drop_r0..r4, counter)는 wav만 있고 호출부가 없다. 호출부는 전투·보스·UI 담당 브랜치가 연결한다.
- 2026-11-06: 호출부 연결 완료: hit_<무기>(Combat.HitSnd), 보스 roar/slam/breath(World.BossSnd, 해시박스 Sound에도 같은 함수), 텔레그래프 경고(Warned 플래그로 상자당 한 번, 보라·큰 것=warn_big, 주황 반격=telegraph_counter), loot_drop_r0..4, forge_ok/fail, portal_open/enter, 층별 발소리(34px마다 a/b 교대, 0.55 음량, 키 step), UI 소리. 새 id는 SfxGain 표에 없으면 0.85라 presets의 lv가 음량을 정한다. 연결한 id가 wav인지는 selftest가 검사하고, autoplay 로그의 `sfx id=횟수` 줄로 실제 호출을 확인한다(Audio.Triggered, 자동 플레이에서만 집계). 연사되는 새 소리는 OverlapKey 접두사(hit*, step_*)에 맞춰 이름 짓는다.
- 2026-11-11: 행성 콘텐츠 효과음 42종(node_*, dig_*, rune_*, explore_*, thief_*, meteor_* 등)은 `docs/content/planet-content-sfx.md` 표가 호출 시점·담당(sites/life)을 정한다. 연사 소리(node_hit_*, dig_*, explore_tick, thief_hit, burrow_spawn)는 lv를 -4~-12로 낮추고 OverlapKey로 묶었다. 에코 꼬리가 길이를 1초대로 늘리므로 스팅은 에코 탭 수까지 합쳐 1.2초 안에 둔다.
