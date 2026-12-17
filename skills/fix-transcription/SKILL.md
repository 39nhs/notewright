---
name: fix-transcription
description: Correct an automatic transcription (a MIDI written by a transcription model such as Basic Pitch, MT3 or notewright's own `listen`) against the recording it was made from - measure the audio on a bar/cell grid, find the notes that are missing, wrong, an octave off or not there at all, sort the notes into consistent instruments (lead, chords, bass, drums), and deliver a corrected MIDI with a note on every change and on what is still uncertain. Use when the user has a recording plus a transcribed MIDI/score and says it has missing notes, wrong notes, inconsistent instruments, a late start, wrong tempo or bar lines, or asks to check, repair, clean up or "listen and fix" a transcription (채보 보정, 빠진 음, 악기 일관성, 악보 AI).
---

# Fix a transcription by measuring the recording

A transcription model writes most of the right pitch names and gets the rest wrong in ways that repeat from song to song:
instrument labels that change every few seconds, bass overtones written as chords, kicks written as bass notes, long notes
chopped into 16ths, whole lines an octave off, sections with no drums, a tempo map that wobbles, a late start.
You measure: one pitch at a time, straight from the waveform, on the song's own grid - and you only change what a measurement
or a repeat of the same passage supports.

Work **one song at a time, bar by bar**. Do not run one script over a folder of songs: every rule that was right for one song
was wrong for another (see [reference/pitfalls.md](reference/pitfalls.md)). `draft` is the one exception: it takes its thresholds from
the song itself and leaves what it is not sure of - and it is the first pass, not the correction.

## Tools

```
python3 "<skill>/scripts/ear.py" <song folder> [--mid FILE] [--side] <command> ...        # --help lists the commands
```

`<skill>` is this skill's folder (in the notewright plugin: `${CLAUDE_PLUGIN_ROOT}/skills/fix-transcription`); on Windows use
`python` instead of `python3`. `ear.py` prints text tables except for `compare`, which emits JSON. The helper scripts are not
standard-library only: they need Python 3.9+, `numpy` and `scipy` (`view` also `matplotlib`). If those are missing: on the
user's own computer, tell the user the command (`python3 -m pip install numpy scipy`) and ask before installing; in a
disposable sandbox (claude.ai chat, Cowork, a cloud session), install them yourself. Input audio is WAV: convert mp3/ogg with
whatever the computer already has (ffmpeg, a DAW export) - ask before installing a converter.

Transcription models (Transkun for piano, muScriptor `small` for several instruments) are optional. Use one only when needed,
for example as a reference for chords you cannot tell apart. Setup: [reference/transcribers.md](reference/transcribers.md).

The song folder holds `original.wav`, the transcription `.mid` and `song.json` (`bpm`, `num`, `t0`, `shift`, optional `swing`,
`pickup_beats`, `mid`). A bar is `num * 4` **cells** (16 in 4/4); bars count from 1, cells from 0. Levels are dB of a single
pitch and compare only within one song.

| Command | What it answers |
|---|---|
| `start [--as-written]` | lists the tracks, builds `spec.npz`, measures the grid from the recording (tempo, beat, beat 1, start offset) and writes it to `song.json`; `--as-written` takes the MIDI's own numbers instead. An existing `song.json` is kept |
| `grid [--bpm B] [--span S] [--write]` | the same measurement again with its evidence, against what `song.json` says; `--write` puts it into `song.json` |
| `tempo [--bpm B --span S]` | the real tempo, the beat phase, and which beat is beat 1 (kick / snare / highs per beat) |
| `offset` | how late the MIDI is against the audio, whole song and per 20 s (a drift shows as different values) |
| `onsets <bar> [n] [--summary]` | how far real hits sit from the grid: swing shows as odd cells late, a wrong `t0` as all cells off |
| `form` | bars that sound alike (repeats) and how many notes each track has per bar (holes show at once) |
| `tracks` / `dump <bars>` / `drums <bars>` | what the transcription says, on the grid |
| `hear <bars>` | pitches that newly sound per cell vs the transcription (`=` both, `?` audio only, `h` maybe an overtone) |
| `peaks <bars>` | the loudest pitches per cell - how to read high notes (never from a picture) |
| `level <bars> <cells> <pitches>` | level of given pitches in given cells: compare octaves, compare bars of the same form |
| `fine <bar> <pitches> [c0]` | four 45 ms windows inside each cell: late start, 30 ms blip, tail of the note before |
| `sustain <bars> <pitches>` | level and rise per cell of one pitch: is a 16th-note run really one long note |
| `ghost [--th dB]` | transcribed notes that are silent where they are written |
| `low <bars>` | bass table: each low pitch per cell + kick flags + transcription (glides show as a diagonal) |
| `kick <bars>` / `hi <bars>` / `bands <groups> [--fall]` | drum rulers: kick, 7-14 kHz percussion, rise (and fall) of every band averaged over bars of one form |
| `draft [--mode careful\|normal\|bold]` | a first correction of the whole song: joins chopped notes, removes overtones and silent notes, adds what it is sure is missing; writes `draft_notes.json`, `draft.mid`, `draft_log.txt` with a reason for every change and a list of what it did not decide |
| `diff <bar> <bars>` | what one bar has that bars with the same backing lack: takes a melody out of a thick mix |
| `trace [--file F] [--midi M]` | every corrected note checked one to one against the transcription, and the MIDI against the notes |
| `spec [--file F] [--voices lead=...,keys=...]` | the corrected notes as a notewright song spec, ready to `render` |
| `compare <render.wav> [--t0 S] [--limit N]` | JSON differences in level, bands, stereo width and dynamics on the measured grid |
| `check <render.wav> --t0 S` | bar-by-bar likeness of a render of your corrected notes and the original, whole / bass / top |
| `cmp <bars> <pitches> --wav R --t0 S` | the same ruler on original and render side by side: what only one of them has |
| `notes [track] <bars> [--drums]` | your corrected notes (`*` measured, `~` inferred) |
| `view <bar> [n] [--over FIXED.mid --shift S]` | PNG of the spectrogram with notes drawn on it - evidence for the user, not a pitch reader |

`--side` measures the difference of the stereo channels instead of the mix: panned and wide parts without the centred bass, kick and
lead (`--side peaks 9-12`).

`scripts/fix_template.py` is the skeleton of the per-song correction script (ghosts, bass, lead/chords, voting, kicks,
MIDI + `fixed_notes.json` + `fix_log.txt`); `import ear` gives the same measurements as functions.

For instrument recognition or fitting synthesizer parameters to a recording, pass the aligned notes to the
dedicated [match-timbre skill](../match-timbre/SKILL.md). Reuse its accepted voice map and mix for preview.

## Preview the corrected score

For an audible correction use [direct score preview](reference/preview.md). Run
`python "${CLAUDE_PLUGIN_ROOT}/notewright.py" preview fixed_notes.json --song song.json --prefix mix/take1`
in the song folder. It requires NumPy, SciPy and FFmpeg or imageio-ffmpeg. Follow the installation guidance above.
This synthesizes each note, with one master feeding WAV and MP3. For RE Aoharu's original 101-bar edit use
`--profile aoharu`. Keep the standard profile for other songs. For an approved preview use
`--reference approved.wav --rounds 3`. Read the trial decisions, remaining differences and uncertain bars.
For a format change preserve the saved master via `--master`. Use the engine for a requested arrangement or stems.

## Comparing WAVs without audio playback

For the recording in the song folder, run `ear.py <folder> compare <render.wav>`. It reads the measured grid
from `song.json`. Like `cmp` and `check`, it expects a full extra bar in a spec render when `pickup_beats` is set.
For renders from other tools pass `--t0 S` explicitly (including `--t0 0` when there is no pickup).

For a request to match a previous preview, use **that preview** as the reference for tone and mix. Use the
original recording for transcription. Confirm the file names in the report. If you can only process text,
run this locally and read the JSON. Never claim to have heard the result.

```
python "<skill>/scripts/compare_wav.py" approved.wav new.wav --bpm 120 --beats 4 --reference-start 0.25 --render-start 0 --limit 8
```

Requires numpy and scipy. Set both starts to the corresponding first full downbeat in seconds. Use the BPM's
beat unit for `--beats`. Different sample rates are fine. Split variable-tempo music into constant-tempo sections.
Check `remaining_seconds` (reference, render) and one-sided silence first. Complete common bars only, 1-based.
Bars below -80 dBFS RMS count as silent. An empty `inspect` means no active pair could be compared.

- Positive differences mean more in the render. `median_gain_db` measures overall level. `relative_db` removes it.
- `bands_db` compares each Hz band's share of total power (floor -50 dB). Check bass/kick for 30–150,
  note body for 150–500, lead/guitar for 500–2000, attacks for 2000–6000 and hats/noise higher up.
  These are clues. Several instruments can contribute to one band.
- `side_pp` is the change in side energy share in percentage points. Check panning and room sends.
  `envelope_distance` is 1 minus cosine similarity of 16 RMS slices per bar. Near zero means similar dynamics.
- `inspect` prioritizes outliers. Check alignment and the affected stem or notes before editing. Keep the
  reference fixed, change one factor, re-render and compare the same bars (raise `--limit` to include all).
  Report the measured change and any uncertainty. This cannot prove instrument identity or note accuracy.

For transcription use `ear.py` commands `check` and `cmp` against the recording. Both resample the render if needed
and honor `--side` on both files. Check the same pitches on adjacent bars before deciding to change notes.

## Workflow

Full detail with the commands and thresholds: [reference/method.md](reference/method.md). The order matters - every later
step is wrong if the grid is wrong.

1. **Set up the song folder** (`start`). Read the track list sceptically: the names are labels the transcriber changed its
   mind about, not instruments.
2. **Check the grid before any note.** `start` has measured it: one fixed tempo from the recording (the transcriber's tempo
   map is thrown away), where the beat is, which beat is beat 1, and how late the MIDI is. Read its report. Every line that
   starts with `!` is a doubt it could not settle - beat 1 not certain, a beat that moves (rubato), no clear beat, notes
   closer together than a 16th - and is yours to settle with `tempo`, `offset`, `drums` and `onsets --summary` before going
   on. Verify any detected pickup (`pickup_beats`), swing (`swing`) and the meter (`num`) separately. Then `dump` a
   bar you can check against `drums` and `hear`. `draft` measures the grid again and says so when `song.json` does not fit.
3. **Map the song.** `form`: sections, repeats (likeness ≥ 0.95 = the same music), bars where a track has no notes although
   the level is the same as its neighbours.
4. **Draft.** `draft`, then read `draft_log.txt`: the note counts, the removed notes, the pieces it says it cannot tell apart, the
   bars where a layer may be missing. Render and `check` the transcription and the draft with the same instruments before you
   build on it. Start `fix.py` from its notes (`ear.load_notes('draft_notes.json')`) or from the transcription (the template).
5. **Go through the song section by section**, in this order, measuring before changing:
   bass (`low`, `fine`) → drums (`kick`, `hi`, `bands`; calibrate each ruler on bars where the transcription has drums) →
   melody (`peaks`, `hear`, octave checks with `level`) → accompaniment (`ghost`, `sustain`, voting among bars of the same
   part). Put each decision into the song's `fix.py`, not into the output files.
6. **Render and compare.** Run `trace` and verify it says `consistent`. For direct preview run `check` and
   `cmp` with `--t0` set to song.json's t0. Engine `spec` renders use the pickup convention above. Inspect bars
   far below neighbouring bars with `low` and `peaks`. Check whether the original simply lacks low end there.
7. **Report** ([reference/report.md](reference/report.md)): what was in the transcription, what was wrong, what you changed
   and why, and a "low confidence" list. Draw before/after `view` pictures of the passages you changed most.

## Rules

- **Measure, then change.** A note is added only when it is measured in that bar, or when bars that sound alike have it *and*
  it sounds in this bar. A note is removed only when it is silent where it is written. Otherwise leave the transcription as it
  is and put the doubt in the report.
- **Calibrate every ruler on this song** where the transcription is clearly right, before trusting it where the transcription
  is empty. A ruler that was right in the last song (a kick band, a threshold) is a hypothesis in this one.
- **Velocity records provenance:** 100 = as transcribed, 78 = measured or moved from a bar that sounds alike, 64 = inferred
  from the pattern. Never blur these; the user filters on them.
- **A missed detection is not an absence.** In dense passages `hear` finds a quarter of the notes that are really there;
  repeated notes do not rise. Absence needs a level measurement (`ghost`, `fine`), not a missing onset.
- **Do not fill chord tones in dense choruses.** A real chord tone and a wrong semitone next to it differ by about 6 dB there;
  say so instead of guessing.
- **Separate timbre from pitch.** Measure attack, release, band balance and stereo width against the requested
  reference. Treat instrument identity as a hypothesis. State which observations came from measurements or direct
  listening. If audio is unavailable, use the [measured trial loop](reference/preview.md).
- **Keep the transcription and every script.** The corrected MIDI is always regenerated from the original transcription by
  `fix.py`; the user can see and undo each rule.
- **One fixed render is not proof.** `check` shows where to look; it cannot say a note is right. State what was verified by
  measurement and what only by likeness.

## With notewright

- `notewright.py listen <wav>` gives a first tempo / meter / key / section estimate and its own score estimate
  (`.transcribed.json`, `.mid`). Use it as a second opinion on tempo and form, or as the transcription to correct when the user
  has none - the method is the same.
- `spec` preserves separate tracks. Inspect the generated instrument map before rendering. The roles are
  `bells, lead, guitar, keys, bass, drums, pad, blip, drop` and default to [Orchard](../compose-song/reference/instruments.md#orchard)
  (keys uses willow-piano, drums uses gm-kit to preserve GM percussion). The normal NumPy and SciPy environment
  can build these locally. Pass `--voices drums=synth:score-kit` for the old reduced drum map. Unrecognized names default to keys. `--voices guitar=...` overrides a role.
  To route an exact track name by onset bar, add this optional field to `song.json`:
  `"score_roles": {"Synth lead":{"lead":"*", "blip":"8,16", "pad":"9-12"}}`.
  The star covers unlisted bars and pickups. Other ranges must be disjoint. Only use a drop for an unbent
  trigger note. Check the printed `--t0` and render. `render --pdf` gives sheet music.
- `listen <render.wav> --spec <spec> --bars A-B` zooms into drum steps and notes heard per beat - a different ruler for the
  same bars when `ear.py` is ambiguous.
