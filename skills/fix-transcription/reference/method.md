# Method, step by step

`E` below stands for `python "<skill>/scripts/ear.py" <song folder>`. Bars count from 1, cells from 0 (16 per 4/4 bar).
All thresholds are starting values in dB; each one was re-tuned per song. Calibrate, then trust.

## 0. What the measurements are

| Measurement | How | Why this way |
|---|---|---|
| `tone(p, t, w)` | one DFT bin at the pitch's frequency over a Hann window that starts at `t` | no filter bank to smear time; any window length |
| window per pitch | 2.6 periods of the semitone spacing, 40-130 ms (`win(p)`) | 40 ms cannot split semitones below A5; long windows blur cells |
| `onset(p, c)` | level just after the cell minus level just before it | a *new* note rises; a held note does not |
| `prom(p, c)` | level minus the **median** of the pitches 2-5 semitones away | a drum hit raises every pitch; the median ignores chord tones (a max of ±3-4 would let chord tones cancel each other) |
| `heard(p, c)` | rise ≥ 8 and prominence ≥ 8 (6 / 8 in quiet passages, 9 / 12 next to snares and cymbals) | both needed: rise alone fires on drums, prominence alone on held notes |
| `level(p, c)` | 90 ms window starting 20 ms into the cell | skips the attack smear of the cell before |
| `fine(p, c)` | four 45 ms windows, 31 ms apart | pitch names blur, but time does not: late starts, blips, tails |
| `kk(c)` | the **smallest** of several low pitches (D2, F#2, A2) | a kick raises all of them, a bass note one |
| band envelope | 4th-order band-pass, squared, 3 ms mean | `rise` = 5..45 ms after the cell against 50..10 ms before it |
| `hi_cell(c)` | 7-14 kHz envelope: peak and rise inside the cell | hats, claps, tambourine, crash - above everything pitched |
| `barvec` / likeness | per bar: 12 time steps × semitone spectrum, log-compressed, normalised; cosine | repeats (`form`), render check (`check`) |

The semitone spectrogram (`spec.npz`: 16384-sample windows up to B2, 8192 to B4, 4096 above) is only used for whole-bar
likeness, `offset`, `tempo` and pictures. Notes are always decided with `tone`.

## 1. Set up

```
E start --title "<song>"        # track list + spec.npz + the grid measured from the recording -> song.json
E tracks
```

`start` keeps a `song.json` that is already there (`grid --write` replaces the grid in it); `start --as-written` writes the
MIDI's own tempo and bar lines without measuring.

Check the track list for the classic shapes: labels that change every ~10 s for the same part; one "piano" track that holds
everything for the second half of the song; a "synth lead" that plays 40 notes a bar inside a fourth (it is the chord
accompaniment); an "electric bass" whose range runs up to G4 (a riff is in there); drums that stop where the labels change.

## 2. The grid

`start` (and `grid`, any time later) measures the four numbers and prints the evidence for each:

```
tempo   130.00 BPM  (the transcription: 1 tempo, 129.99 for most of the time); the best 16th grid stands 1.91 times above an average one
        per 20 s block the beat sits +0 +0 +0 ms from this grid
beat    the four 16th positions carry  100   41   71   45 % of the onset energy -> beats at 0.020 s + n * 0.462 s
beat 1  beat        1    2    3    4    counted from the first beat in the recording
        -> bar 1 starts at 0.482 s (margin 0.55); the transcription draws the same bar lines
shift   -1.3463 s  (written in the MIDI; pitch content says -1.324)
```

- **Tempo:** the 16th grid that collects the most onset energy, searched 3 BPM either side of the tempo the MIDI holds for
  most of its time (not its first tempo, which is often a pickup's). A round number wins when the recording is too short to
  tell it from the best one. The block line is the check: all blocks near 0 = one tempo.
- **Beat:** the 16th position that carries the most onset energy; on a tie, where the harmony changes and notes start.
- **Beat 1:** the beat where the sound changes most from bar to bar and where the longest transcribed notes start. `margin`
  is how far it stands above the next beat (under 0.05 it says so and keeps the earlier beat).
- **Shift:** the `bar_offset=<seconds>` the transcriber wrote into the MIDI, else the lag at which the pitch content of MIDI
  and recording agree, refined on the onsets.

Against grids set by hand for 47 produced tracks it gave the same tempo, beat and bar lines in 46 (the 47th: two beats apart,
and it had said beat 1 was a close call) and called the one free-tempo recording unsteady. The transcription's own bar lines
agreed with the recording in only about half of them, so they are shown but not used. It does not look for a pickup, swing,
a meter the MIDI does not state, or a tempo change: those are the steps below. A line with `!` means do the step by hand.

By hand, in order, writing each result into `song.json`:

1. **Start offset.** Some transcribers start their MIDI late and say so inside it (`start` reads a
   `bar_offset=<seconds>` marker). Otherwise `E offset`: the best lag, whole song and per 20 s. The same lag in every block =
   the MIDI is only late (`"shift"`). Different lags = it drifts; the cell mapping (below) absorbs up to tens of ms.
2. **Tempo.** `E tempo --bpm <guess> --span 3` (`--span 30` when the transcriber's tempo map wanders). The recording of a
   produced track has one tempo to 0.01 BPM; the transcriber's map with 45 tempo changes is noise. If the note times are
   already right in seconds, they only need to be put on the fixed grid.
3. **Beat 1.** `tempo` prints kick-band / snare-band / high-band strength per beat counted from the phase it found. The beat
   with the kick is beat 1, the beats with snare or clap are 2 and 4. Set `t0` to the first beat 1 of a full bar. Notes before
   it are a **pickup**: set `"pickup_beats"`, and the written MIDI gets a pickup bar in front (so `check --t0 <one bar>` and
   `view --over FIXED.mid --shift <t0 - one bar>`).
   If the four 16th phases come out "100 0 100 0" the phase may be an 8th off - confirm with the transcribed kicks
   (cells 0, 4, 8, 12).
4. **Swing and residual offset.** `E onsets <bar> 8 --summary`. Real hits should sit within a few ms of the grid. Odd cells
   late by the same ~45 ms = 16th swing: `"swing": [0, 0.333, 0.5, 0.833]`. Everything off by the same amount = adjust `t0`.
   A solo keyboard intro can sit 20-30 ms late (slow attack) without the grid being wrong.
5. **Transcription → cells.** `Song.q(note)` maps each transcribed onset to a cell by dynamic programming: the error of
   each onset continues smoothly from the one before, so a block that is 40 ms late stays in its cells instead of flipping
   to the next one. It maps onto a *straight* 16th grid even in swung songs, because transcribers write swung notes at
   straight positions; measurements (`cell_t`) and the written MIDI use the swung grid. If the transcribed onsets lean one
   way by a constant (median of the residuals), add that to `shift`.

Sanity check: `E drums 5-8` should show kicks on beats and snares on 2 and 4; `E hear 5-6` should show mostly `=`.

## 3. The form

`E form` - per bar: level, notes per track, and the bars that sound like it.

- Likeness ≥ 0.97: the same music; the two transcriptions of it can be compared note for note - where they differ, one is
  wrong, and the audio says which.
- 0.90-0.97: the same part with a different arrangement (a second verse with more layers). Borrow rhythm patterns, not notes.
- A bar whose level matches its neighbours but whose track has few or no notes: the transcriber skipped it.
- Bass-only likeness (`Song.sim(a, b, lo=28, hi=48, steps=16)` from a script) = 1.00: the same bass line.

Write the form down (sections with bar ranges) before touching notes; everything later refers to it.

## 3b. The draft

```
E draft                         # --mode careful | bold, --tracks keep (the transcription's tracks instead of roles)
E trace --file draft_notes.json --midi draft.mid
```

The transcription is mostly right, so it is the teacher. `draft` measures every (pitch, cell) of the song, learns from the transcribed
notes what "a note starts here" looks like in this recording, and judges each bar with a model that has not seen it or its neighbours.
No threshold is a level from another song:

- **Chopped notes first.** Four or more short notes of one pitch in a row are one held note when they rise no more than any other
  cell of that pitch nearby does - judged only where those cells stay quiet. In a dense mix every cell "rises" by 7-10 dB and a real
  repeated guitar note looks exactly like a held one: such runs stay as written and are listed.
- **Removed** (always with the reason in the log): silent where written (it does not stand out, or it is as quiet as a pitch
  nobody wrote and stands out less than a heard note does); hardly believed and no louder than the overtone the note
  under it gives anyway; a smear of the louder semitone beside it; a bass octave 12 dB or more under the bass; written where the
  same pitch was still sounding, with no new stroke and 10 dB under where that note began (a ringing note written twice).
- **Added:** what the model believes at least as much as places that are transcribed (the limit is the lowest belief at which 80%
  of such places are), that rises or repeats, stands out, is louder than an overtone and is not a layer that only the fuller
  bars have. 78 when it is heard in the bar, 64 when it comes from bars that sound alike.
- **Drums:** each piece is learned from the bars that have it and only used when it can be told apart there (the precision and recall
  are printed). A section without any drums transcribed stays empty: see 5.
- **Not decided** goes to the end of the log: notes it doubts, notes it half believes, bars where a whole layer may be missing.

What it is worth, on six spoiled copies of three songs with a known score (12% of the notes and 8% of the bars left out, 6% wrong notes):
precision 0.93 → 0.96-0.97, recall 0.81-0.84 → 0.87-0.92, 88-97% of the added and all of the removed notes right. With long notes
chopped as well and one part missing from every verse: precision 0.54-0.71 → 0.79-0.90, but at most a fifth of the missing part came
back. On seventeen real recordings the render came closer to the original in every one (median likeness up 0.001-0.021) and stayed
behind the correction by hand in eleven of them, mostly the top line: go on with the sections below.
On 48 further recordings run unattended from the WAV and the MIDI alone (the grid as `start` measured it, compared with voices
that hold): closer in 32, the same within 0.002 in 12, further in 4 (median +0.006, best +0.024, worst -0.011).

When `transcribed_there` is far under 0.8 the transcription does not fit the recording: check the grid before anything else.
`draft` measures the grid itself first and prints `! the grid in song.json does not fit the recording` with what is off.

## 4. Bass

```
E low 9-12                      # level of every low pitch per cell, kick flags, transcription
E fine 25 G1,G2 0               # inside the cells: when does it start, how long
E level 25,26 0,4,8 G1,G2       # which octave
```

Decide per section, in this order:

1. **Where is the bass written?** Its own track, the bottom of a piano track, or nowhere. If one repeat has it on its own
   track and another mixed into the piano, take the separate one for both (bass likeness 1.00).
2. **One note at a time.** Of an octave pair (`D1+D2`) one side is 20 dB weaker when measured over the whole note. A fifth
   or octave above the bass with the same onset and length is an overtone. The lowest written note may itself be the second
   harmonic of the real bass (`A2+E3` over an A1): measure an octave below in a cell without a kick.
3. **Is it the kick?** A low note written in a kick cell: does its octave above still sound 60 ms later (bass) or is it gone
   (kick)? Compare with the same line in a section where that cell has no kick. A "kick" that sounds only in a narrow band
   (F#2-G2) with nothing below D2 is a bass pickup note, not a kick.
4. **Rhythm.** Transcribers write one long note where the bass plays two, or 16ths where it holds. `fine` over the bar; a
   cut cell is 20 dB down. Average bars of the same form when single bars are noisy. A bass ducked by the kick (sidechain)
   is empty for the first 90 ms of the cell and then full - that is not a ghost.
5. **Glides.** At section changes `low` may show the loudest row moving down a semitone or more per cell (an 808 or a
   slide). The transcription has a hole or one long note there. Write it as steps on the loudest pitch per cell and say
   "glide" in the report.
6. **Low end that is not there.** If the original has no energy below ~70 Hz in a section (filtered intro), leave the
   transcribed notes: a filter is not a note change. Say so in the report.

Pitch names in the lowest octave: single pitches a semitone apart (G#1 / A1) may not separate even with long windows; split
them by their second harmonic (G#2 / A2), otherwise follow the transcription's pitch name and measure only "does it sound,
which octave, how long".

## 5. Drums

Rulers, each to be **calibrated on bars where the transcription has drums**:

```
E kick 13-16                    # kk per cell, kicks it finds, kicks the transcription has
E hi 13-16                      # 7-14 kHz: level and rise per cell
E bands 13,17,33 14,18,34       # rise of every band, averaged over bars of the same form
```

- **Kick:** `kk` (smallest of D2 / F#2 / A2) ≥ about -36 and at least 6 dB above the cell before. Check that it finds the
  transcribed kicks of a bar that has them (in one song 36 of 37). Change the pitches when the bass plays in that range
  (`--pitches`); in dense guitar songs a single narrow band that the bass does not reach (e.g. 66-88 Hz) was the only
  working ruler; two bands rising *together* (66-88 and 98-125 Hz) separate kick from a bass note that raises one.
- **Hats / claps / tambourine / crash:** `hi`. The same rhythm cells in a keyboard-only passage are the baseline; a cell 10 dB
  above it is percussion. Claps on 2 and 4, off-beat 8ths = hats, all 16 cells rising = 16th hats, a hit on beat 1 of a
  section with a long tail = crash. A level that swells with no rise is a reverse cymbal - not written as drums.
- **Snare:** the 1.5-5 kHz band is covered by guitars and chords in dense songs. If it does not find the transcribed snares
  in a calibrated bar, do not use it; take the snare from the pattern.
- **Sections without transcribed drums:** find the section of the same form that has them (`bands` rows equal cell by
  cell), move the union of its bars' patterns, re-measure the kicks. Vel 78 where the band supports the cell, 64 where it
  does not. When nothing in the song has drums transcribed, average the bands over bars of the same form, write what they
  show at 78, and put "drums not backed by the transcription" at the top of the report.
- **Nothing but a few rises:** add `--fall`. Over the bars of one section a drum shows as a cell that rises 9 dB or more *and* drops
  10 dB or more inside the cell in one band (often 150-400 Hz for a soft kit); a chord coming in rises and stays.
- **Fills:** a transition bar with low bass-likeness - print the loudest low pitch per cell; toms step down cell by cell.
- A tambourine/shaker written as long 16ths may be the high transients of a strummed riff: does it still sound in bars where
  the riff rests?

## 6. Melody

```
E peaks 13-16 --lo C5 --hi C7   # loudest pitches per cell
E hear 13-16 --lo A4            # new notes per cell vs transcription
E level 13 0,2,4 F#5,F#6,F#4    # octave check
```

- **Find where the melody is.** A high lead (whistle, bell) is the loudest thing in its range and easy to follow. It may be
  written one or two octaves low inside a guitar/organ track, split between tracks whose labels change, or missing in one
  of two repeats.
- **Octave.** Measure the written octave, one above and one below, plus a control shifted by a semitone (if the control
  scores as well, the test is not telling you anything). If the twelfth above the written note sounds with it, the written
  note is the fundamental. A pure tone has only the fundamental. A note in the lead range can be the 2nd/3rd harmonic of a
  lower instrument.
- **Doubling.** Two instruments in octaves: the transcriber writes one. Check in a place where one of them rests. Octave
  doubling shows as the upper octave 10-17 dB above what a harmonic would give; ±3 dB is a single line.
- **Timing.** A lead with a slow attack rises ~60 ms late and gets written one cell late; a scoop gets its passing note
  written. Follow one pitch in short windows (`fine`) to see where it really starts and whether it is re-struck (the level
  drops and comes back).
- **Lead vs accompaniment in one track:** range plus length plus chord size (e.g. top note ≥ A4 is melody unless it is the
  top of a repeated 4-note chord). It is a rule, so write the rule into the report.

## 7. Accompaniment

```
E ghost --th -62                # transcribed notes that are silent
E sustain 15 F#5                # one pitch per cell: level and rise
```

- **Ghosts.** Notes below about -62 dB (lows: -46) where they are written are removed. Look inside the cell (`fine`,
  windows 1-3) so a late-starting note is not thrown out. Typical ghosts: a swell written as 16ths on B4/B5/B6; a low note
  one or two octaves under an off-beat chord; the bottom G2-A2 of a chord that is the bass's overtone.
- **Chopped long notes.** A run of 16ths on one pitch with a steady level and no rise after the first cell is one note.
- **Chords written early.** Off-beat chords get written on the beat before, or twice. Count how many of the chord's pitches
  rise in each cell.
- **Voting.** Bars of the same part (likeness ≥ 0.95, checked): count each (cell, pitch) across them. In ≥ 2/3 of the bars =
  part of the pattern; in one bar only = noise candidate. Add a pattern note to a bar that lacks it **only if it sounds
  there** (level guard - otherwise voting brings back the ghosts you removed, and a chorus that thickens over time gets
  notes it does not have yet). 78 if `heard`, else 64.
- **Bass overtones in the chords.** A note at +12 / +19 / +24 semitones over the bass, in the same cells as the bass and
  nowhere else, is the bass (an 808's third harmonic is loud). Remove it from the chords.
- **What not to do:** do not add single chord tones in a dense chorus on the strength of one measurement. Write "not
  filled" in the report.

## 8. Render and compare

Write the notes (`fix.py` → `<title> (fixed).mid`, `fixed_notes.json`), render them, then:

```
E check render.wav --t0 <seconds of bar 1 beat 1 in the render>
E cmp 25,26 G1,D3 --wav render.wav --t0 <same>
```

- **Compare versions only with the same instruments, and try two sets** (one that decays, one that holds). A decaying piano scores a
  held note chopped into 16ths *higher* than the held note, because the repeats keep the level up: in one song the raw transcription beat the
  corrected notes 0.764 to 0.746 on a piano and lost 0.747 to 0.768 on a voice that holds.
- The bass needs a voice that holds as well. The built-in `synth:score-bass` dies away (it is gone after 2.4 s), so a chopped
  bass note that was rightly joined into one long note scores *lower* than the chopped one: four songs lost 0.012-0.018 with it
  and 0.002-0.005 with a bass that holds. Register one with `notewright instruments synth` (the same partials, no slow decay)
  and pass it as `--voices bass=local:<name>`.
- A note both versions have must be on the same instrument in both: sort the first version into roles and keep each note there.
- Typical: whole 0.80-0.90, bass 0.90+, top 0.80-0.85. Timbre sets the ceiling; do not chase the number.
- One section far below the rest: measure its octaves first (a theme written one octave low gave 0.52 against 0.8
  elsewhere), then its bass.
- Bass likeness 0.2-0.6: first look whether the original has any low end there. If not, nothing is wrong.
- `cmp` shows cell by cell what only the render has (a note that is not there) and what only the original has (missing).
- Wait for the render to finish before `check`: a renderer that writes the file at the end leaves the previous WAV in
  place while it runs.
- If a bass synth without harmonics makes the comparison blind in the low-mid range, give the render's bass a third
  harmonic rather than adding notes.

## 9. In a script

```python
import ear
S = ear.Song(folder)                       # song.json, original.wav, the .mid; spec.npz on demand
Q = [S.q(n) for n in S.notes]              # dict(c, d, p, v, tr); drums: S.drums
cell = S.at(13, 6)                         # bar 13, cell 6
S.level(p, cell); S.onset(p, cell); S.heard(p, cell); S.fine(p, cell); S.sustain(p, c0, c1)
S.is_kick(cell); S.hi_cell(cell); S.rise('snare', cell); S.sim(13, 17)
ear.write_midi(S, [(name, gm_program_or_None, channel, notes)], path); ear.save_notes(path, [(name, notes)])
```

Write long one-off probes as files next to `fix.py` and keep them: they are the record of how each decision was measured.
