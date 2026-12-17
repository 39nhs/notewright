---
name: compose-song
description: Compose, arrange, mix or render a song, melody, BGM, loop or score with Notewright. Choose relevant personal references when available and deliver WAV, stems, MIDI, MusicXML, PDF, Unity song folders or MML. 작곡, 편곡, 믹싱, 렌더링.
---

# 작곡하기

이 파일에서 두 단계 위인 플러그인 루트에서 `python notewright.py <명령>`을 실행한다. macOS·Linux는 python3을 쓴다.
기존 프로젝트는 원본을 남기고 새 버전으로 작업한다.

1. **방향 잡기**. 이번 요청의 느낌, 용도, 길이, 악기와 출력 형식을 파악한다. `setup --technical`로 실행 환경을 확인한다.
   사용자가 새 참고곡을 주면 [레퍼런스 등록 절차](../reference-library/SKILL.md)를 따른다.
   `refs ideas "이번 요청" --project "작업명" --tags "관련 장르 악기 용도"`로 짧은 사례를 가져온다.
   기본은 4개다. 더 넓게 봐야 하거나 사용자가 많이 참고하라고 하면 `--all`로 개수 제한 없이 모두 가져와 맞는 것을 고른다.
   사용자가 취향 반영을 끄면 `--off`를 쓰고 이전 기록을 읽지 않는다.
2. **스케치**. 현재 요청을 우선한다. 프로젝트 평가, 맥락에 맞는 확인된 취향, 곡에서 발견한 기법 순으로 살펴본다.
   like와 dislike의 방향, 사용자의 원문과 맥락을 확인한다. suggestion은 선택지다. 상충하거나 어울리지 않으면 건너뛴다.
   선율, 리듬, 화성, 음색 중 떠오르는 재료로 짧게 만든다. 참고곡에서 얻은 기법은 새 소재에 응용한다.
3. **편곡**. [스펙 형식](reference/spec.md)에 맞춰 JSON으로 적고 `instruments find <검색어>`로 소리를 고른다.
   스케치를 재생하며 구간을 잇고 곡 전체로 확장한다. `render "song.json" --technical --preview`로 확인할 수 있다.
   [악기 문서](reference/instruments.md)에서 악기와 라이선스를 확인한다. VST3는 Windows x64만 지원한다.
   Orchard가 있는 버전에서 첫 합성에는 NumPy와 SciPy가 필요하다. 없다면 사용자 동의를 받고 같은 Python에서
   `python -m pip install numpy scipy`로 설치한다. 설치가 어려우면 내장 음원이나 이미 생성된 악기를 쓴다.
4. **확인과 전달**. `check "song.json" --technical`로 형식을 확인하고 `render "song.json" --technical --listen --credits`로 출력한다.
   들을 수 있으면 재생해 보고, 어려우면 구간별 레벨·음색·어택과 음 누락, 피크를 확인해 의도와 비교한다.
   소리의 균형을 다듬고 결과물과 필요한 크레딧을 전달한다. 기본 출력은 WAV, MIDI, MusicXML이다.
   필요하면 `--stems`, `--pdf`(MuseScore), `--unity`, `--score-only`를 사용한다. 세부 옵션은 `render -h`에서 확인한다.
5. **기록**. 참고한 항목과 실제 적용한 구간을 `refs log "작업명" --version "v1" --brief "요청" --used 3 5 --applied "2절에서 반주만 변경" --output "결과물 경로"`처럼 남긴다.
   실제로 쓴 항목만 기록하며 없으면 `--used`를 생략한다. 기록을 원하지 않으면 저장하지 않는다.
   이후 사용자 반응은 [평가 절차](../reference-library/SKILL.md)에 따라 해당 작업에 연결한다.
