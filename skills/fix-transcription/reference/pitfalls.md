# What transcriptions get wrong, and what the measurements get wrong

Collected over fifteen produced tracks (synth and band arrangements) corrected one at a time.
Each line was a mistake first. "Check" names the command that shows it.

## Timing and grid

| Symptom | Cause | Check |
|---|---|---|
| "The first bar is missing" | the MIDI starts late by up to a bar; the amount may be written inside the MIDI as a marker | `start`, `offset` |
| Every bar line is one beat off | the transcriber put the first note on beat 1; the song starts with a pickup | `tempo` (kick beat = beat 1), `drums` |
| Tempo map with dozens of changes (97-108, 104-160) | noise; the recording has one tempo | `tempo --span 30` |
| A whole section sits a fraction of a 16th late | transcribed times shift in blocks | `offset` per block; `Song.q` maps by continuity |
| Notes land one cell late after rounding to the nearest cell | onsets lean +20 ms or drift -20..+50 ms in blocks | residual median → `shift`; never round to nearest |
| Off-beat notes all displaced | the song swings (beat = 0, 1/3, 1/2, 5/6) | `onsets --summary`: odd cells +45 ms |
| In a swung song the odd-cell notes sit 40 ms *early* against the swung grid | transcribers write swing at straight positions | map transcription on the straight grid, measure and write on the swung one |
| A note that anticipates the beat (cell 7, 15) is written on the beat (8, 0) | same | `fine` on both cells |
| Beat phase an 8th off | 16th phases tie "100 0 100 0" | transcribed kicks on cells 0/4/8/12 |
| A pad's chord change written one cell late; the song's first chord missing | slow attack | `low` / `sustain` around the change |
| Tempo and beat right, every bar line two beats off | the transcriber's bar lines say nothing about beat 1 (they agreed with the recording in half of 40 songs; a start offset of exactly one beat is its default, not a measurement) | `grid`: the beat-1 rows and the margin |
| The song at half its tempo (60 for 120), four notes to a cell | the transcriber counted the beat at half speed | `grid` doubles the tempo when most gaps between note starts are shorter than a 16th, and says so |
| The MIDI's first tempo is far from the song's | a lead-in or pickup got a tempo of its own | `grid` starts from the tempo the map holds longest |
| Notes seconds after the recording ends | the transcription was made from another cut, or wrote notes into the fade-out | `draft` drops and counts them |
| Notes before bar 1 | a pickup | `grid` sets `pickup_beats`; the written MIDI gets a bar in front |

## Instrument labels

- The label of one part changes every ~10 s (clean guitar → e-piano → acoustic guitar → piano). Late in the song everything
  collapses into one piano track and bass and drums disappear. → Assign by role, one instrument per role.
- "Synth lead" can be the 16th-note chord accompaniment (many notes per bar inside a narrow range) while the melody sits in
  the piano track in octaves.
- "Electric bass" can hold a complete piano riff; split by range, and decide left hand vs bass from a repeat where the bass
  is written separately.
- A bell lead can sit two octaves low inside a guitar track; later the same melody is labelled organ.
- The same line can be written twice, in two tracks an octave apart. Decide the octave by measurement, drop one, but keep
  the dropped track as evidence that "something is at that cell with that pitch class".
- One piano track holding chords + bass doubling + solo splits by range **and** length (below C3 = bass; 2-cell notes in
  C3-E4 = chords; above F4 and 1-cell = solo, in one song).
- Some transcriptions are a single piano track with zero drums. Split bass by pitch, then call a pitch a chord tone when it
  appears three times in groups of three or more notes in the bar; the rest is melody. Report it as a rule.

## Bass

- Overtones of the bass are written as accompaniment notes: same onset, same length, an octave / fifth / two octaves above.
  Sometimes as a whole 16th line (pedal A1 written as A2, E3, A3; higher harmonics growing as a filter opens).
- The harmonics 4-10 of a low note form a chord (F1 → F3 A3 C4 D#4 F4 G4 A4). When bass and chords hit the same cell you
  cannot tell whether a chord is there - do not add one; note it.
- The lowest written note may be the 2nd harmonic of the real bass (`A2+E3` for A1).
- Clean synth basses get written as octave pairs; one side is 20 dB down over the note's real length (measure to the next
  bass note - a note written one cell long often lasts much longer).
- The kick is written as a note (`B1`, `C2`). Kick only: the octave above is gone (< -51) after 60 ms. Kick + bass: -35..-44.
- The kick's low ring is not a pitch: if G#1-C#2 looks identical in bars with different chords, it is the kick. (This almost
  created a bass line for a section that has none.)
- The kick's body band (80-90 Hz) also catches bass E2 / F#2. A "kick" whose pitch follows the chords is a bass ornament.
- A narrow-band low hit (only F#2-G2) with nothing below is a bass pickup, not a kick.
- When a keyboard chord strikes, the low band jumps for 45 ms too. Read the bass 60 ms into such a cell. Transcribers
  habitually add `C2+C3` under chords.
- 808-style basses glide at section changes; the transcription leaves a hole or a long `B1+B2`. Their third harmonic is loud
  (-28 dB) and looks like a low chord tone.
- A sidechained bass is silent for the first 90 ms after a kick/snare and then full. Looking only at the start of the cell
  removes real notes; a truly empty cell is below -60 throughout.
- The semitone spectrogram cannot split E1-C2; use `tone` with long windows, and even then G#1 vs A1 may tie - use the
  second harmonic.
- Low bass-likeness in a section may mean the original filtered the lows out there (30 dB down below 70 Hz). Not an error.

## Drums

- Drums often exist only in the first part of the transcription (they stop where the labels change), start too late (the
  audio has them 20 s earlier), or are missing entirely.
- Kick and snare bands are buried under bass and chords in dense songs. Which band works differs per song: verify on bars
  with transcribed drums before using any of them.
- 40-110 Hz as one band flags every bass onset as a kick. Use `kk`, or two narrow bands that must rise together.
- A ruler built on the kick's ring (G1-A1 after the hit) fails in songs whose bass plays there.
- A quiet section's transcribed "kicks" with no low-band energy (15-25 dB under the loud section) are the riff's low notes.
- The transcriber writes the same chorus's hats differently every bar (all 16ths ↔ nearly none). Trust the 7-14 kHz band.
- Measuring one bar at a time is noisy; average bars of the same form.
- Build-ups read well from band rises (snare in quarters → 8ths → 16ths).
- Swung songs need swung measurement cells, or every odd cell misses.

## Melody and upper parts

- Leads are written 1-2 octaves low, or dropped; octave pairs can be a full octave low as a pair (the lower line does not
  rise at all, the upper one and the octave above it do).
- A repeat can have the melody in a different octave each time (only upper / only lower written). Measure both octaves per
  cell. Re-struck same pitches do not show as a rise - mark those 64.
- A theme written as one line can really be in two or three octaves, the upper ones louder (found from a render likeness of
  0.52). Long notes may survive only in the upper octave; short notes vary too much bar to bar - move the long ones only.
- A struck bell leaks into the pitch an octave below and gets counted as a chord tone. Accept a pitch only if it shows more
  than once in the bar and again in the repeat.
- The first cell of a note may brush the neighbouring semitone: a bend or scoop, the pitch stays.
- Chords written an octave high in one of several identical bars: both octaves measure the same in all of them.
- Long notes chopped into 16ths; swells written as repeated B4 / B5 / B6.
- A long chord may simply not be there (an 18-cell chord with no sound; found from bass likeness 0.33).
- In the final held chord one pitch is 10 dB above the rest: that line is the melody. Check whether a note written one cell
  long actually rings to the end.

## Measurement traps

- 40 ms windows do not separate semitones below A5 (G3, A3, B3 are one blob). Use the per-pitch window (`tone` default).
- The 93 ms spectrogram smears a swung 98 ms cell. Timing questions go to `fine`.
- Drum hits raise every pitch: require prominence over the median of neighbours 2-5 semitones away.
- `heard` misses most correctly transcribed notes in dense passages. Pool the repeats (count per cell and pitch over all
  repeats, trust 8 of 8) - and remember that kick and bass harmonics also score 8 of 8, so read it together with the vote.
- Spectrogram pictures mislead: the pitch axis looks half a row off, and a wide high range (C5-C10) showed bands a fourth
  away from the measured pitch. Decide pitches with `peaks` / `level`, use pictures as illustration.
- A note "missing in only one bar" is not automatically missing: arrangements thicken. Add only if it sounds there.
- Voting brings back removed ghosts unless the vote has the same level guard.
- When choosing which bars lack notes, count only notes that were in the transcription - not notes already moved in.
- Moving anything between repeats needs the repeats to *sound* alike first (≥ 0.88 for patterns, ≥ 0.95 for notes), and a
  second time round a song may have a different melody over the same chords.
- Comparing two versions by likeness: a note both versions have must play on the same instrument in both. Sorting each version
  into lead, chords and bass anew moves dozens of notes to another voice and shifts likeness more than the corrections do.
- Likeness cannot judge an overtone that was removed: the render's voices have weaker overtones than the recording, and the
  wrong note was standing in for them. A song can lose 0.01-0.02 from removals that are right. Known scores judge those.

## Automatic rules that failed on known scores

Tried for `draft` on songs whose true score is known, and left out. Do not bring them back as a rule; use them as a question.

- "It starts here and in the bars that sound alike, so it is a note" (to find a layer missing everywhere): 100% right in one song, 3% in
  another, where drums with a pitch repeated just as faithfully. It is only listed as "a layer may be missing".
- "Not distinguishable from a held note, so it is one" in a dense mix: it helped the known scores (which were not that dense) and
  made four of seventeen real songs worse, the fast ones with a strummed or muted guitar. No evidence is not evidence of a hold.
- Joining runs of two or three short notes, alone or pooled per pitch: it joins real repeated bass notes.
- Reading bass strokes from the low band's envelope over the whole song: kicks and the decay of the last note hide them. It works
  for one section at a time, when the table shows clear strokes.
- Beat 1 from the transcription's bar lines, or from where the kick and the snare are strongest: the first is right in half the
  songs, the second fails wherever the kick plays all four beats or there are no drums. How much the sound changes from bar to bar
  found the hand-set beat 1 in 44 of 46 songs; together with the beat-level change and the held notes, 46 of 47.
- "As quiet as a pitch nobody wrote, so it is not in the recording" for a note that stands 6 dB above its neighbours: in a quiet
  passage of a piano solo that took the melody (the render lost 0.02 in four bars). A note that stands out like a heard one stays.
- "A note written while the same pitch still rings, with no new stroke, is that note ringing": safe only for a note the model hardly
  believes (under 0.1) that has fallen 10 dB. At a belief under 0.2 it takes real repeated notes that are played softer.

## Limits (say them in the report)

- This is reading a spectrum, not hearing. Presence of single chord tones inside a dense chorus cannot be decided.
- Timbre is not measured: instrument names are role names.
- Gliding, bent or filtered sounds are written as plain notes with a remark.
- Likeness to a render is bounded by the render's sounds; it locates problems, it does not certify notes.
