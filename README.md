# notewright — Claude Code 작곡 플러그인

Claude가 **com.graze.music 엔진(재생 V3)** 으로 곡을 작곡·편곡·믹싱하고 **WAV, 스템, MIDI, 악보(MusicXML/PDF), Unity 곡 폴더**로
출력하는 Claude Code 플러그인입니다. 엔진(`engine/`)을 Unity 없이 컴파일해 오프라인으로 렌더링합니다.

**Fable (high), Astra (high), carbon(high) 이상의 모델 사용을 추천합니다.(opus, sol, neon에서는 곡 카피능력이 부족함)**

이 프로젝트는 com.graze.music Unity 모듈과 **따로 개발**합니다. 엔진은 2026-10-01에 Unity 모듈에서 복사해 왔고, 2026-10-10에 그쪽
1부 완성 시점 엔진으로 한 번 다시 맞춰 재생 V3를 여기서 출시했습니다(Unity·게임 전용 코드 제외). 그 밖에는 서로 병합하지 않습니다
([AGENTS.md](AGENTS.md)). `--unity` 출력은 Unity 모듈의 song.json 형식입니다.

## 원곡에 맞춰 음색 추정 및 합성 조정하기

독립 스킬 [match-timbre](skills/match-timbre/SKILL.md)는 WAV와 시간축을 맞춘 채보에서 악기 후보를 찾고
배음, 미세 음정, 어택, 감쇠와 드럼 노이즈를 조정한다. 추정이 불확실하면 기존 악기 배정을 유지한다.
중단한 작업은 같은 입력과 출력 폴더에 `--resume`을 붙여 이어간다.

```
python notewright.py match-timbre ref.wav fixed_notes.json --song song.json --out fit
python notewright.py preview fixed_notes.json --song song.json --map fit/roles.json --mix fit/mix.json --prefix mix/fitted
```

## 교정한 악보의 WAV·MP3 미리듣기

```
python notewright.py preview fixed_notes.json --song song.json --prefix mix/take1
python notewright.py preview fixed_notes.json --song song.json --prefix mix/test --reference approved.wav --rounds 3
```

음표마다 소리를 합성하고 한 마스터에서 WAV와 MP3를 만든다. 두 번째 예시는 기준 WAV와 마디별 차이를 측정하고
강약, 주파수 대역, 스테레오 폭을 한 번에 하나씩 조정한다. 결과와 채택한 설정은 JSON에 남긴다.
NumPy, SciPy와 FFmpeg 또는 imageio-ffmpeg가 필요하다.
[악기·구간 설정과 작업 재개](skills/fix-transcription/reference/preview.md)를 참고한다.
기존 엔진의 악기와 스템, 악보 출력은 `render`를 쓴다.

## 할 수 있는 것

1. **가상악기 자동 탐색 / 내 컴퓨터 악기 사용**
   - **Orchard 79종**이 새 곡의 기본 악기입니다. 피아노와 첼로를 포함한 음정 악기 73종, 드럼·타악기 키트 6종입니다.
     합성 코드를 플러그인에 포함했습니다. 첫 사용 시 필요한 악기만 로컬에서 생성하고 다음부터 저장된 파일을 사용합니다.
     [악기 선택과 심벌 건반표](skills/compose-song/reference/instruments.md#orchard)
   - **전자음악용 저음 프리셋 10종**은 808 킥과 베이스, 드릴 슬라이드, 퐁크, 하드스타일, 퓨처 베이스, 브레이크코어에 맞춰 합성합니다.
     [808 사용법](skills/compose-song/reference/instruments.md#electronic-bass)에서 ID와 슬라이드 설정을 확인하세요.
     전용 프리셋은 180 Hz 로우 셸프로 깊은 저역의 진폭을 약 1.4배 높입니다. 트랙의 `effects.EqLowDb`를 0으로 설정하면 보강을 끕니다.
   - 조건(“따뜻한 패드”, “첼로 피치카토”, “드럼”)으로 검색해 가장 맞는 악기를 고르고, 필요하면 자동 다운로드
   - 내장 신스 11종(서브 베이스, 리드, 패드, 일렉 피아노, 벨, 플럭, 드럼킷 …) — 다운로드 없음
   - 엔진 내장 신스(V3): 프리셋 19종(애시드 베이스, 브라스, 재즈·록·가스펠 오르간, FM 일렉 피아노·벨, 웨이브테이블 패드 …) 또는 직접 설정
   - 내 녹음(WAV)을 타임라인에 오디오 구간으로 배치(페이드, 반음, 템포 워프)
   - **VSCO 2 Community Edition** 오케스트라 67종(현악, 목관, 금관, 하프, 피아노, 타악기 …, CC0) — 쓰는 샘플만 받음
   - 내 컴퓨터의 **SFZ 악기, 음이름이 붙은 WAV 세트, 드럼 원샷 폴더, graze `Instruments~` 라이브러리**를 스캔해 등록
   - **VST3 악기·이펙트(Windows x64 전용)**: 설치된 VST3를 `plugins`로 찾아 악기와 인서트 이펙트로 사용(파라미터·오토메이션·상태/프리셋).
     **macOS, Linux, claude.ai/Cowork 샌드박스 등 Windows가 아닌 곳에서는 사용할 수 없습니다**(렌더가 오류로 멈추고, MIDI·악보는 만들 수 있음)
   - AU/AAX 플러그인과 Kontakt는 어디서도 직접 로드할 수 없습니다 → WAV/SFZ로 내보낸 뒤 스캔(스킬 문서에 방법 있음)
2. **V3 엔진으로 원하는 형식의 작곡·믹싱**
   - 곡 스펙(JSON): 악기 · 트랙 · 패턴(이벤트/멜로디/드럼 그리드) · 섹션 구성 · 템포 변화 · 마스터/트랙 이펙트 · 글리치 구간
   - V3: 오토메이션·모듈레이터(LFO, 팔로워) · 믹스 버스·센드·사이드체인 · EQ·코러스·리버브·앰프·캐비닛·IR · 트루 피크 리미터와
     음량 목표(LUFS) · 음표별 벤드·비브라토·아티큘레이션 · 음표 변주 · 스윙 · 서스테인 루프 · 타임스트레치 · 테이프 스톱
   - 렌더 리포트(피크, RMS, 섹션별 음량, 트랙별 음량, 클리핑, 드롭된 노트)와 자동 조언으로 Claude가 수치 기반 믹싱
3. **LLM이 못 듣는 부분을 숫자로**
   - 렌더 전 음악 점검(`check`): 조성 밖 음, 멜로디와 지속음의 반음 충돌, 코드와 어긋난 멜로디, 음역, 킥·베이스 정렬, 똑같이 반복되는 구간
   - 곡의 모양과 작법 점검(`music.shape`, `music.craft`): 구간별 반주 밀도·파트 수·세기·주선율의 음역·들어가는 자리·마디당 음 수·가장 긴 음,
     그리고 곡을 단조롭게 만드는 버릇(마디마다 같은 보컬 리듬, 마디에 갇힌 소절, 당김·긴 음 없음, 으뜸음 맴돌기, 근음만 치는 베이스,
     같은 길이의 화음, 한 마디짜리 드럼, 계단·상투 진행)
   - 렌더 분석: 통합 음량(LUFS)·트루 피크, 5개 주파수 대역(믹스·구간·스템별), 스테레오 폭, 스템끼리 가리는(마스킹) 대역 → 조언으로 정리
   - 이전 렌더와 비교(`changes`), 빠른 미리듣기(`--preview`), 오류마다 올바른 표기 예시
   - **듣기(`listen`, `render --listen`)**: WAV를 사람이 듣고 말하듯 데이터로 정리 — 구간(스펙의 구간, 없으면 질감이 바뀌는 곳을 찾아
     A1·B1·A2…로 이름 붙임)별 에너지(곡 안에서 0-10)·음량·라우드니스(sone)·날카로움(acum)·밝기·폭·박당 타격 수·드럼·음역·코드와
     앞 구간에서 무엇이 바뀌었는지, 마디별 표와 `--bars`로 확대한 드럼 스텝·들린 음, 스펙이 있으면 트랙마다 믹스에서 실제로 들리는
     음의 비율(묻힘), 스템이 믹스보다 몇 dB 아래인지. 찾은 점(후렴이 안 올라감, 에너지가 평평함, 같은 마디 반복, 갑자기 튐, 빈 마디,
     거칠거나 묵직한 구간, 묻힌 트랙)마다 위치·근거·바꿀 스펙 수단을 붙이고, 이전 듣기와 비교(`changes`)
   - **소리만으로 악보 추정**: 녹음의 템포·박·조성·마디별 코드·구조와 함께 음을 받아 적어(배음 합 기반 다성 음높이 + 드럼 타격 추정)
     멜로디·화음·베이스·드럼 트랙의 편집 가능한 스펙과 MIDI·MusicXML로 저장(`--stems`면 스템마다 한 트랙). 템포를 알면 `--bpm`
   - **효과음**: 짧은 소리는 엔벨로프(어택·감쇠·꼬리)·음색·음높이와 효과음 관점의 지적(타격감, 무게, 날카로움, 꼬리 길이)
4. **작곡 보조**
   - 코드 진행만 쓰면 반주 생성: 보이싱(부드러운 성부 진행)·베이스 라인(루트·5도·옥타브·워킹)·아르페지오·드럼 그루브(홀수 박자 묶음을 따름)
   - **폴리미터**: 마디와 다른 길이로 도는 리프(`cycle`), 레인마다 길이가 다른 드럼(`polymeter`), 곡 전체로 이어지는 주기(`align: song`)
   - 레퍼런스: MIDI 파일의 템포·박자·조성·마디별 코드 읽기와 스펙 변환(`midi`), 녹음의 템포·박 감지(`tempo`), 녹음의 구조·코드·악보 추정(`listen`)
5. **채보 보정(`fix-transcription` 스킬)**: 악보 AI가 녹음을 받아 적은 MIDI를 그 녹음과 대조해 고칩니다 — 녹음을 마디·칸(16분) 격자 위에서
   음높이 하나씩 재서 빠진 음·없는 음·옥타브가 틀린 음·토막 난 긴 음을 찾고, 템포·첫 박·못갖춘마디·스윙을 바로잡고, 10초마다 바뀌는
   악기 이름표를 역할(가락·화음·베이스·드럼)별 트랙으로 정리합니다. 넣은 음은 세기로 출처를 남기고(100 채보 · 78 측정 · 64 추론),
   `ear.py start`가 녹음에서 격자(고정 템포·박·첫 박·MIDI가 늦게 시작하는 양·못갖춘마디)를 스스로 재서 적고 못 정한 것은 `!`로 알리며,
   `ear.py draft`가 그 곡의 채보 자체로 기준을 맞춰(곡마다 정한 값 없음) 잘린 음·배음·울리는 음을 두 번 적은 것·빠진 음을 자동으로 1차 보정하고, 나머지를 사람이나 Claude가 이어서 고칩니다.
   고친 곳과 확신이 낮은 곳을 적은 수정 내역을 함께 냅니다. 보조 스크립트(`skills/fix-transcription/scripts/ear.py`)는 numpy·scipy가 필요합니다
6. **출력**: WAV(48 kHz 24-bit 기본) · 트랙별 스템 · MIDI · MusicXML 악보 · PDF 악보(MuseScore 설치 시) · Unity `SongJsonBuilder` 폴더 ·
   **게임 연주용 MML**(마비노기 PC·모바일, 로스트아크: 트랙마다 `MML@멜로디,화음1,화음2;`, 글자 수 제한에 맞춤. 마비노기는 긴 트랙을 모두 1마디에 함께 시작하는 악보로 나누고 늦게 나오는 줄은 쉼표로 채움, `--limits`로 글자 수 기준, `--drums names`로 음이름 드럼, `--voices all`로 화음 전부 쓰기. 로스트아크는 마디 단위로 이어지는 파트로 나눔. 드럼은 n코드. 로스트아크는 게임이 지우는 3·6·12·24·48분 음가를 쓰지 않고 셋잇단을 64분 격자에 맞춤, `mml --compare`로 게임이 읽는 그대로의 비교용 스펙. 로스트아크 악기 음역 검사: 음역 밖 음은 마디와 함께 경고하고, 음역에 맞는 악기를 추천하며, `--range octave`로 옥타브 보정)

## 설치

필요: **Python 3.9+**와 렌더러를 실행할 .NET 중 하나.

| OS | 렌더러 런타임 (하나만 있으면 됨) |
|---|---|
| Windows | **.NET 8 SDK** (`winget install Microsoft.DotNet.SDK.8`), 없으면 기본 .NET Framework 4.x (설치 불필요) |
| Linux | **.NET 8 SDK** (`sudo apt-get install dotnet-sdk-8.0`) 또는 Mono (`sudo apt-get install mono-devel`) |
| macOS | **.NET 8 SDK** (`brew install --cask dotnet-sdk`) 또는 Mono (`brew install mono`) |

어느 런타임이든 바이트 단위로 같은 소리를 냅니다(엔진 테스트를 Mono와 .NET 양쪽에서 실행). .NET SDK가 있으면 먼저 쓰고,
.NET Framework나 Mono보다 약 2배 빠릅니다. 작업을 시작할 때 Claude가 `setup`으로 환경을 점검하고 고칩니다: 설치된 런타임마다 시험 렌더를 해서 잘 되는 것 중 가장 빠른 것을 고르고(깨진 설치는 건너뜀), 폴더 쓰기 권한·여유 공간·다운로드 경로를 확인하며, 결과는 환경이 바뀔 때까지 캐시합니다. 런타임이 없어도 MIDI와 악보는 만들 수 있습니다(`render --score-only`).
PDF 악보는 선택 사항: [MuseScore](https://musescore.org).

Claude Code에서:
```
/plugin marketplace add 39nhs/notewright
/plugin install notewright@notewright
```
claude.ai 채팅·Cowork에서는 **Customize → Plugins**에서 마켓플레이스 `39nhs/notewright`를 추가해 설치합니다. 그곳의 코드 실행
환경에 .NET이 없으면 Claude가 Ubuntu 패키지 저장소에서 `dotnet-sdk-8.0`을 설치하고, VSCO 2 악기는 github.com에서 git으로 받습니다
(claude.ai 기본 네트워크 설정 “패키지 관리자만”에서 허용되는 주소들). 설치할 수 없는 환경이면 MIDI와 악보만 만들어 줍니다.
로컬 클론으로 시험할 때: `claude --plugin-dir /path/to/notewright`.

설치 후 “신나는 8비트 보스전 BGM 1분짜리 만들어서 wav랑 악보로 줘”처럼 요청하면 `compose-song` 스킬이 동작합니다
(`/notewright:compose-song`으로 직접 호출도 가능).

## 명령어 (Claude가 쓰는 CLI, 직접 써도 됨)

```bash
python3 notewright.py setup                               # 환경 점검·수정 + 렌더러 빌드와 시험 렌더(첫 실행 시 C# 컴파일러 자동 다운로드), 결과 캐시
python3 notewright.py instruments info orchard:studio-kit  # 합성 전에도 타격음 건반표 확인
python3 notewright.py instruments fetch orchard:willow-piano orchard:linden-cello  # 로컬 합성
python3 notewright.py instruments find warm pad           # 악기 검색
python3 notewright.py instruments scan ~/Samples/MyPiano  # 내 악기 등록
python3 notewright.py instruments synth soft-key voice.json  # 숫자(배음·감쇠·떨림)로 적은 악기를 합성해 등록
python3 notewright.py new mysong.json --template bossa    # 템플릿(new만 치면 목록: pop, orchestral, mathrock, bossa, ambient, blues, folk68)
python3 notewright.py check mysong.json                   # 컴파일 + 요약(렌더 없음)
python3 notewright.py render mysong.json --stems --pdf --unity
python3 notewright.py render mysong.json --section chorus # 일부만 빠르게
python3 notewright.py render mysong.json --stems --listen # 렌더하고 듣기: 구간별 에너지·찾은 점·트랙이 들리는지
python3 notewright.py listen take.wav                     # 녹음 듣기: 템포·구조·코드 + 악보 추정(.transcribed.json/.mid/.musicxml)
python3 notewright.py listen take.wav --bars 9-12         # 9-12마디 확대: 드럼 스텝과 들린 음
```
결과물: `<스펙 폴더>/out/<제목>/` 에 `<제목>.wav`, `.mid`, `.musicxml`(+`.pdf`), `report.json`, `stems/`, `unity/`.
사용자 데이터(다운로드한 악기, 카탈로그, 빌드된 렌더러)는 `~/.notewright`(`NOTEWRIGHT_HOME`으로 변경).

스펙 형식과 작곡/믹싱 가이드: [compose-song 스킬](skills/compose-song/SKILL.md) ·
[spec](skills/compose-song/reference/spec.md) · [instruments](skills/compose-song/reference/instruments.md) ·
[mixing](skills/compose-song/reference/mixing.md) · [composition](skills/compose-song/reference/composition.md) ·
[styles](skills/compose-song/reference/styles.md) · [songwriting](skills/compose-song/reference/songwriting.md) ·
[listening](skills/compose-song/reference/listening.md).
곡은 요청과 레퍼런스 또는 스타일 카드에서 출발해 [songwriting.md](skills/compose-song/reference/songwriting.md)의 순서(설계표 → 훅 → 선율 → 파트 → 구간 연결 →
`check`로 재고 고치기)로 씁니다.
예제(스타일 카드별 템플릿): [pop](examples/pop.json) · [orchestral](examples/orchestral.json) · [mathrock](examples/mathrock.json) ·
[bossa](examples/bossa.json) · [ambient](examples/ambient.json) · [blues](examples/blues.json) · [folk68](examples/folk68.json).
예제의 템포·조·화성·악기는 그 카드의 선택일 뿐 기본값이 아닙니다.

### 개인별 평가 기록 연결

```
python notewright.py taste link "owner-taste.md"
python notewright.py taste add "선율의 같은 끝맺음이 반복됨" --song "곡 이름" --watch 321
python notewright.py taste show
python notewright.py taste unlink
```

`link`는 사용자가 지정한 UTF-8 Markdown 또는 텍스트 파일의 경로를 개인 데이터 폴더의 `taste.json`에 저장합니다.
`setup`은 매번 해당 파일을 다시 읽고 최근 로컬 평가도 함께 출력합니다. 연결한 뒤에는 `setup`과 `taste`의 출력에
개인 기록이 들어가므로 공개 로그에 올리지 마세요. 연결 원본은 읽기 전용이며 `add`는 이 컴퓨터의 개인 기록에만 추가합니다.
`unlink`는 원본과 로컬 평가를 보존하고 외부 파일 연결을 끊습니다. `NOTEWRIGHT_HOME`마다 구성이 독립적입니다.

`--watch`와 이전 이름 `--avoid`는 음형의 반복을 살펴봅니다. `music.tasteReview.usage`에서 구간과 성부별로
실제 음과 축약한 선율을 구분합니다. 한 번 나온 순차 진행을 지우거나 검사 결과를 0으로 맞출 필요가 없습니다.
[화성 다변화 지침](skills/compose-song/reference/styles.md#74-phrase-alternatives)은 같은 선율과 박자 위에서
여러 진행을 비교하고, 코드가 바뀌어도 분산화음 반주가 계속 같은 모양인지 점검합니다.
[사용 범위와 한계](skills/compose-song/reference/taste.md)를 참고하세요.

### 선택 사항 · 빠른 화성 전개

기본 작곡에서는 선율에 잘 맞는 순차 진행과 반복을 살립니다. 코드 길이가 일정해도 그대로 둘 수 있습니다.
특정 음형이 자주 나온다는 이유로 다른 선율이나 빠른 코드 변화를 추가하지 않습니다.
빠른 화성은 이번 요청에서 명시한 구간에만 적용합니다. 다음 곡의 기본 취향으로 이어지지 않습니다.

“멜로디와 드럼은 유지하고 후렴 화성만 휙휙 바꿔줘”처럼 요청하면
[빠른 화성 전개 지침](skills/compose-song/reference/rapid-harmony.md)을 사용합니다.
내성의 반음 이동, 차용화음, 일시적인 전조, 대리화음 등으로 목적지까지 가는 경로를 세 가지로 구상합니다.

```
python skills/compose-song/scripts/style.py draw --rapid --lock hook --lock pulse
python skills/compose-song/scripts/style.py harmony "Eb Ebaug Eb6 Eb7 | Abmaj7:2 Gm7b5 C7b9 | Fm9:2 Bb7:2 | Ebmaj9:4" --per 1 --beats 16
```

두 번째 명령은 악보에 쓰기 전 16박에 화음 10개가 맞게 들어가는지 확인합니다. 첫 화음을 포함하며
같은 음 구성의 반복과 베이스만 달라지는 전위는 화음 수를 늘리지 않습니다. 실제 연주 음표는 별도로 확인합니다.

### 같은 장르에서 다른 곡 쓰기

새 곡은 [작곡 지침](skills/compose-song/reference/styles.md#04-three-directions)에 따라 리듬·훅·화성·악기 역할·형식·강약 전개를
세 방향으로 구상합니다. 사용자가 지정한 조건을 유지하면서 최근 곡과 가급적 네 가지 이상 다르게 씁니다.
채보와 기존 곡 수정에는 원래 설계를 유지합니다.

```
python skills/compose-song/scripts/style.py draw --lock form
python skills/compose-song/scripts/style.py compare old.mid "Lead" new.mid "Theme"
```

첫 명령은 형식을 유지합니다. 결과의 `seed`와 옵션을 기록하면 `--seed`로 재현할 수 있고, 다음 곡에서는 선택한
`code`를 `--avoid`로 최대 세 개까지 제외할 수 있습니다. 두 번째 명령은 MIDI 트랙에서 다섯 음의 음정 간격과
시작 간격이 일치하는 위치를 찾습니다. 전체 곡의 유사도는 악보와 `check`의 구간별 변화도 함께 보며 판단합니다.

## 구조

| 경로 | 내용 |
|---|---|
| `.claude-plugin/` | 플러그인 매니페스트, 마켓플레이스 |
| `skills/compose-song/` | Claude 작업 절차 + 참조 문서 |
| `skills/fix-transcription/` | 채보 보정 스킬: 절차 + 참조 문서(방법·함정·보고 꼴) + 보조 스크립트(`scripts/ear.py` 측정, `draft.py` 자동 1차 보정, `fix_template.py`, `midi_io.py`) |
| `notewright.py`, `notewright/` | Python: 악기 카탈로그(`catalog`, `sfz`, `synthkit`, `additive` 숫자로 정의한 합성 악기), 스펙 컴파일러(`spec`), 내보내기(`midi`, `musicxml`, `export`), 듣기 해석(`listen`), 엔진 빌드/실행(`engine`), CLI |
| `engine/Runtime/` | 음악 엔진(C#, 재생 버전 V1·V2) — [재생 버전](engine/playback-versions.md) |
| `engine/Renderer/` | 헤드리스 렌더러: [song.json](engine/song-json.md) → 엔진 → WAV + 리포트, WAV 분석(`tempo`, `listen`) |
| `engine/Tests/` | 엔진 테스트(재생 지문 포함): `bash engine/run-tests.sh` (Mono), `NOTEWRIGHT_RUNTIME=dotnet bash engine/run-tests.sh` (.NET) |
| `data/registry.json` | 다운로드 가능한 라이브러리 목록(VSCO 2 CE, 고정 커밋) — `tools/build_vsco2_registry.py`로 생성 |
| `examples/`, `tests/` | 예제 스펙, 플러그인 테스트(`python3 -m unittest discover -s tests`) |

## 네트워크와 파일

플러그인은 아래만 내려받고, 사용자 데이터를 외부로 보내지 않습니다.

- Mono·.NET Framework로 렌더할 때만, 첫 렌더에 C# 컴파일러 Roslyn 4.8.0 패키지 1회 —
  `https://api.nuget.org/v3-flatcontainer/microsoft.net.compilers.toolset/` (.NET SDK는 자체 컴파일러를 써서 받지 않음)
- Orchard는 음원 파일을 내려받지 않습니다. 첫 합성에 필요한 NumPy와 SciPy가 없다면 같은 Python 환경에서
  `python3 -m pip install numpy scipy`로 준비하세요. 플러그인은 패키지를 자동 설치하지 않습니다.
  `instruments fetch orchard:studio-kit`, `check`, `render`는 요청한 악기를
  `~/.notewright/libraries/orchard-v1/<악기>/`에 생성합니다. `check --no-fetch`는 저장된 악기만 사용합니다.
  `new --original-sounds`는 예제의 원래 악기를 유지합니다. 기존의 명시적 악기 ID와 개인 샘플은 그대로 사용할 수 있습니다.
  검색 결과는 달라질 수 있으므로 재현할 때는 `find:` 대신 선택한 ID를 직접 저장하세요.
- VSCO 2 CE 악기: 곡에 쓰는 샘플만 — `https://raw.githubusercontent.com/sgossner/VSCO-2-CE/<고정 커밋>/`, 이 주소가 막혀 있으면
  같은 커밋을 git으로 `https://github.com/sgossner/VSCO-2-CE`에서 (필요한 파일만 받는 임시 저장소, 받은 뒤 삭제)
- 압축 파일로 배포되는 무료 악기(`instruments fetch`로 받을 때만, 처음 한 번): GitHub 릴리스
  (`https://github.com/freepats/…`, `https://github.com/sfzinstruments/karoryfer.emilyguitar/…`,
  `https://github.com/facebookincubator/Meta-open-sound/…`), `https://archive.org/download/SalamanderGrandPianoV3/…`,
  `https://freepats.zenvoid.org/Organ/RockOrganEmulation/…`. 고정한 SHA-256으로 확인한 뒤 `~/.notewright/libraries/<라이브러리>/`에
  풀고 압축 파일은 지웁니다. `.7z`는 설치된 7-Zip이나 `py7zr`로 풉니다. 주소가 막혀 있으면 직접 받은 파일을
  `~/.notewright/downloads/<라이브러리>/`에 두고 다시 fetch하거나, 푼 폴더를 `instruments scan`합니다.
- `setup`/`doctor`는 위 악기 주소에 접속되는지 확인합니다(작은 파일 1개 요청, 또는 `git ls-remote`). `setup`은 `~/.notewright`에 `setup.json`(점검 결과 캐시)과 `runtime.json`(검증된 런타임)을 씁니다.
- 플러그인이 시스템 패키지를 직접 설치하지는 않습니다. claude.ai·Cowork 같은 일회용 실행 환경에서는 스킬 안내에 따라 Claude가
  `dotnet-sdk-8.0`을 OS 패키지 저장소에서 설치할 수 있고, 내 컴퓨터에서는 설치 명령을 알려 주기만 합니다.
- `fix-transcription` 스킬의 보조 스크립트는 numpy·scipy를 씁니다(그림은 matplotlib). 플러그인이 직접 받지는 않고, 없으면 스킬 안내에 따라
  Claude가 내 컴퓨터에서는 설치 명령(`python3 -m pip install numpy scipy`, `https://pypi.org`)을 알려 주고 물어본 뒤에, 일회용 실행 환경에서는 직접 설치합니다.
  작곡·렌더(`notewright.py`)는 계속 표준 라이브러리만 씁니다.
- 위 파일과 빌드된 렌더러, 악기 카탈로그는 `~/.notewright`(`NOTEWRIGHT_HOME`)에 저장합니다. 렌더 결과는 스펙 폴더의 `out/`에 씁니다.
- `instruments scan`은 사용자가 지정한 폴더만 읽습니다. `render --pdf`는 설치된 MuseScore를 실행합니다.

## 한계

- 엔진은 파트당 샘플 1개를 재생: 트랙은 사용한 샘플 영역마다 파트를 하나씩 쓰고, 곡당 최대 32파트(초과 시 자동으로 영역을 합침).
- 리버브·EQ·오토메이션·피치벤드 없음(에코, 필터, 컴프, 드라이브, 게이트, 글리치는 있음). 벨로시티 레이어는 기본 하나(재생 V3에서 악기에 `"layers": "all"`을 적으면 모든 층).
- 악보는 박마다 32분음표/16분 셋잇단 격자로 양자화, 트랙당 최대 4성부, 트랙당 보표 1개(그랜드 스태프 없음), 빔/박 묶음은 표기 앱에 맡김.
- Claude는 소리를 들을 수 없어 수치로 믹싱합니다(`listen`도 측정일 뿐 귀가 아닙니다). 최종 판단은 직접 들어 보고 피드백해 주세요.
- 악보 추정은 근사치입니다: 믹스에서는 받아 적은 음의 약 3/4이 맞고(단선율·스템은 거의 다), 빽빽한 화음과 작은 패드는 음을 잃고,
  같은 음 반복은 합쳐질 수 있으며, 드럼은 믹스에서 F1 0.75-0.96(지속되는 베이스 아래의 킥, 밝은 리드 아래의 스네어를 가장 많이 놓침).
  느린 곡을 두 배 템포로 읽는 실수와 스윙은 자동으로 바로잡고, 3박/4박과 선법(리디안·믹솔리디안 등)도 찾습니다(예제 7곡 블라인드: 템포·박자·조성 모두 정답).
  그래도 틀리면 `--bpm`·`--beats-per-bar`를 주면 됩니다. 토닉 화음에 거의 안 가는 ii-V 위주 곡은 조성이 근소한 차이로 정해집니다(`keyConfidence`).

## 라이선스

코드: [GNU GPL v3](LICENSE) (`GPL-3.0-only`). 사용·수정·배포할 수 있으며, 수정본을 배포할 때는 수정했다는 사실과 날짜를 표시하고
소스 코드를 같은 GPL v3로 공개해야 합니다. 이 플러그인으로 만든 음악(WAV, MIDI, 악보 등)은 만든 사람의 것이며 GPL의 적용을 받지 않습니다.
악기: 내장 신스는 생성음(CC0), VSCO 2 CE는 CC0 1.0(Versilian Studios), 스캔한 사용자 라이브러리는 각자의 라이선스를 따릅니다.
`render --unity`는 사용한 악기 출처를 `CREDITS.md`로 남깁니다.
