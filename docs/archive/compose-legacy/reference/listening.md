# Listening: what a WAV sounds like, as data

You cannot hear. `listen` measures a WAV (your render, the user's recording, a reference song, a sound effect) and lays it out the
way a listener would talk about it: where the sections are, how big each one is, what changes into it, which parts can be picked
out, what the chords and the tune are, and what sounds weak, flat, buried, repeated or harsh, with the spec levers that change it.

```bash
python3 notewright.py render song.json --stems --listen            # a render: sections, findings, which tracks can be heard
python3 notewright.py listen take.wav                              # a recording: tempo, bars, sections, chords + a score estimate
python3 notewright.py listen take.wav --bpm 96 --beats-per-bar 3    # when you know better than the detection (it says how it decided)
python3 notewright.py listen out/x/x.wav --spec song.json --bars 9-12   # zoom: drum steps and the notes heard, beat by beat
python3 notewright.py listen hit.wav                               # a short sound: envelope, tone, pitch, effect findings
```

Output (JSON on stdout; everything is also kept in `<wav name>-listen/listen.json`, or `--out`):

| Key | What it says |
|---|---|
| `tempo` | `source` spec / detected / given, `bpm`, `confidence` (below 0.5 the grid is a guess: give `--bpm`), `beatsPerBar` and `meter` (how 3 or 4 was chosen), `downbeatSeconds`, `adjusted` when the detector's tempo was corrected (half time, 3:2, swing) with `detectedBpm` |
| `key`, `keyConfidence`, `tuning` | the key with its mode (major, minor, dorian, mixolydian, lydian, phrygian); `keyConfidence` is its margin over the next tonic (under 0.1: check it by ear); `centsFromA440` of a recording |
| `overview` | level, loudness (sone, 0 dBFS taken as 100 dB SPL), sharpness (acum; ~1 soft, ~2 bright, >2.2 piercing), brightness (Hz), width, bands |
| `sections[]` | `bars`, `time`, `energy` (0-10 **within this song**), level, loudness, brightness, sharpness, width, `onsetsPerBeat`, `drumsPerBar`, `notesPerBar`, `range`, `chords`, `repeatedBars`, and `into`: what changed from the section before (energy, levelDb, width, onsetsPerBeat, brightHz, sharpness, `topNote` in semitones) |
| `findings[]` | `priority` (1 first), `where` (section, bars, time), `aspect`, `finding`, `evidence`, `try` (levers) |
| `audibility` | with a spec: per track and section, the share of its notes found in the mix by pitch (drums: hits found as onsets of their kind) |
| `stems` | with `--stems`: each stem per section, `levelDb`, `underMixDb` (how far under the mix it sits), `onsets` |
| `bars` | one row per bar (`barFields`): time, level, energy, brightness, sharpness, width, onsets per beat, drum hits (`k4 s2 h8`), chord, notes heard (range ×count), `sameAs` (an earlier bar it sounds like) |
| `zoom` | `--bars A-B`: per bar the drum steps (`x...x...`, one character per grid step) and the notes heard (`beat-in-bar length pitch`, 0 = the bar line, cents when off) |
| `transcription` | without a spec: the score estimate's tracks, grid, progression and files (`spec`, `midi`, `musicxml`) |
| `changes` | what moved since the previous `listen.json` in the same folder (or `--compare FILE`), and findings that are gone |

Without a spec, sections are found where the texture changes (level, band balance, density, register, width, drums) and named by
letter (`A1`, `B1`, `A2` = sounds like `A1`) with a `guess` (intro, verse, chorus, peak, bridge, outro). With a spec, its own
sections and bars are used, so findings point at names you wrote.

## Editing by ear: from the user's words to a change

When the user reacts to a render ("the chorus doesn't hit", "후렴이 약해", "too busy"), do not guess: render with `--listen`,
find the section and the measure their words point to, change the lever, re-render the same range with `--listen`, and read
`changes`. Tell the user what you measured and what you changed, and ask them to listen for it.

| The user says | Look at | Levers in the spec |
|---|---|---|
| chorus is weak, doesn't lift, 후렴이 안 터진다 | `sections[].into` of the chorus (energy, levelDb, onsetsPerBeat, width, topNote), finding `lift` | a layer only there (pad, octave-doubled lead, strings), busier drums (16th hats, crash on bar 1, a fill before), lead a third to an octave higher, wider (pan doubles apart, sends), thin the section before, `masterAutomation` volume dip before it |
| can't hear the melody/vocal, 멜로디가 묻힌다 | `audibility.<lead>`, `stems.<lead>.underMixDb`, the bands where the lead lives | lead gain +2-4 dB or others down, move the lead or the competing part an octave, cut competitors there (`EqMidDb`, `LowPassHz`), pan apart, a brighter or more percussive lead sound |
| muddy, boomy, 답답하다, 먹먹하다 | `bands.lowMid` against `mid`/`highMid`, `brightHz`, finding `tone` | high-pass or lower the pads/keys, fewer notes below C3, the bass alone in the low end |
| harsh, piercing, 귀가 아프다, 쏜다 | `sharpness` (section vs song), `bands.highMid`/`high` | the bright track down or low-passed (only that track; don't darken the whole mix), softer hats, less drive |
| flat, boring, 밋밋하다, 지루하다 | `energy` across sections, findings `arc` and `repetition`, `bars[].sameAs` | take parts out early and add them later, vary every 4-8 bars (fill, counter-melody, drop a part), a breakdown before the last chorus |
| bigger, epic, 웅장하게, 꽉 차게 | `width`, `loudness`, `bands.low`, `range` per section | layers spread in register (low octave + high octave), wider pans, reverb sends, a sub layer, longer notes in the pads |
| thin, weak, light, 가볍다 | `bands.low` vs `mid`, `stems.bass` | bass or kick gain, a sub-octave layer, a fuller chord voicing |
| busy, cluttered, 정신없다 | `onsetsPerBeat`, `notesPerBar`, `zoom` | fewer simultaneous rhythmic parts, longer notes in the accompaniment, leave space where the lead sings |
| groove is weak, 리듬이 약하다 | `drumsPerBar`, `zoom` drum steps, `onsetsPerBeat` | ghost notes, syncopated kick, hats with velocity accents, swing |
| a hole / a jump somewhere | findings `gap`, `jump` | a section missing its parts, a pattern shorter than the section, automation |

`energy` and every section comparison are relative to the song: they say which part is bigger than which, not whether the song is
good. A finding is a lead to check, not a verdict: an intro is meant to be thin, a breakdown is meant to drop.

## Score from audio

`listen <wav>` without a spec writes `<name>.transcribed.json` (an editable spec), `.mid` and `.musicxml` next to `listen.json`:
melody (the top line at or above G3), harmony (the rest), bass (the lowest line below E3) and drums (kick, snare, hat from the
onsets), quantized to `--grid` steps per beat (4 = 16ths, 3 or 6 for triplets), chords per bar in `"chords"`. With `--stems DIR`
each stem becomes its own track (much cleaner than the mix). Bar 1 of the score is the first bar of the audio (`transcription.bar1`).

How the grid is found: the detector's beats, then three corrections (a fast grid whose beats are mostly empty is half time;
kicks and snares a third and two thirds into each beat, as strong as on it, mean three fast beats were read as two, as a 180 BPM
rock song read as 120; an unsure grid whose off-beats are louder than its beats has locked onto swung eighths), then the meter
(3 or 4 beats per bar, from where kicks, note starts and chord changes recur) and the bar line (the beat with the most of them;
on a tie, where the music starts). The key is two steps: the seven notes, then the home note among them (bass, long melody notes, first and last chord).
Measured blind on seven rendered songs (64-138 BPM, swung blues, 3/4, 6/8, lydian, mixolydian, ii-V bossa): tempo, meter and key
all right; a song that rarely lands on its tonic chord wins its key by a small `keyConfidence`.

Check it before using it: is `tempo.confidence` high (else pass `--bpm` and `--beats-per-bar`)? Do the section `chords` make sense
in `key`? Zoom into a few bars (`--bars`) and compare the notes with what the user hears. Measured on rendered songs: about
three in four transcribed notes are right in a full mix (a lone line or a stem: nearly all), octave slips happen on organ-like
sounds, dense chords and quiet pads lose notes, repeated notes may merge, drums F1 0.75-0.96 in a mix (kicks under a held bass and
snares under a bright lead are missed most). Tempo and chords per bar are the most reliable parts; say what you checked.

For a reference song, read `sections` (form and bar counts), `energy` (the arc), `chords` (progression per section) and `range`
into the plan table (songwriting.md), and borrow as songwriting.md allows.

## Sound effects and one-shots

A long file without a beat (ambient, rubato) is still music: `tempo.confidence` is low, and without any pulse the bars are
2-second slots (`tempo.note` says so). A file shorter than 8 seconds without a steady beat is a `sound`: `envelope` (start, peak, `attackMs` in 2 ms steps, `decay20Seconds`
to 20 dB down, `tailSeconds` to 40 dB down, `crestDb`), `tone` (sharpness, brightness, noisiness, tonal, width, bands), `pitch`
(the main note) and findings (soft or instant attack, long tail, little low end, piercing or dull, peaky). Judge them against
the use the user names: a UI click should be short and light, an impact needs a transient and low end, an ambience a long tail.

## Rules

- Say "the analysis shows", never "I heard". Ask the user to listen for the specific thing you changed.
- Read `findings` with `priority` 1 first; fix what the user asked about before anything else.
- Re-listen after each change and report `changes`; stop after two or three rounds and tell the user what is left.
- Listening is analysis only: it never changes the audio or the spec.
