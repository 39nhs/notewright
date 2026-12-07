# What to deliver and how to report it

## Files

| File | Content |
|---|---|
| `<title> (fixed).mid` | type 1, one fixed tempo, time signature, one track per role (lead, chords, bass, drums on channel 10); a pickup is bar 1 |
| `fixed_notes.json` | `{"tracks": [{"name", "notes": [[cell, length, pitch, velocity], ...]}]}` - the same notes for scripts and renders |
| render (`.wav`) | the corrected notes played by any synth, so the user can listen against the original |
| change notes (`.md`) | below |
| `fix_log.txt` | one line per automatic change (`ghost m21 c3 B3 (-68 dB) removed`) |
| pictures | `view` before / after of the passages changed most, named by bar range and section |
| `fix.py` and probes | stay in the song folder: the corrected files are regenerated from the transcription by running it |

Never overwrite the transcription or the recording, and never put results into the folder the transcriptions come from.

## Velocity = provenance

| Velocity | Meaning |
|---|---|
| 100 | as transcribed (possibly re-timed to the grid, re-assigned to another track, or merged from chopped notes) |
| 78 | measured in the audio, or moved from a bar that sounds alike (≥ 0.95) and confirmed to sound here |
| 64 | inferred from the pattern; the measurement neither confirms nor contradicts it |

Say this at the top of the notes. If the user wants musical dynamics later, that is a separate pass.

## Change notes

Write for someone who will open the MIDI next to the original and wants to know where to look. Bar numbers are the bar
numbers of the delivered MIDI. Sections:

1. **What is in the folder** - files, tempo, meter, key if known, bar count, the velocity convention.
2. **What was wrong with the transcription** - in counts and bar ranges: start offset, tempo map, pickup, labels per
   section, where bass / drums / melody were missing, octave errors.
3. **The form** - a table of sections with bar ranges and which sections repeat which.
4. **What was changed** - per role (bass, drums, melody, accompaniment): the change, the bars, the measurement behind it in
   one clause ("m25-27: bass was a hole; 45 ms windows show G1 from cell 0, 6 and 12 at -20 dB"), and the counts
   (notes removed / added at 78 / added at 64 / moved).
5. **Low confidence** - every place where you chose without a clear measurement, and what the alternative is. Also what
   you deliberately did not do (chord tones in the dense chorus not filled; glide written as steps; instrument names are
   roles).
6. **Check** - the three medians from `check` and the lowest bars with the reason for each ("m23 bass 0.53: the original
   has almost no low end in this bar").
7. **Method** - two or three lines: measured from the waveform per pitch and cell, which rulers were calibrated where.

## Honesty rules

- Report a low check value with its cause, or as unexplained. Do not drop it from the table.
- "Measured" means a number was read in that bar. A note carried over from a repeat is "moved", even at 78.
- If a whole role (usually drums) has no support in the transcription, say so in the first lines, not in section 5.
- Arbitrary choices (thresholds, which of two equal octaves, the lead/chords split rule) are listed once, together.
- If something could not be produced on this computer (mp3, PDF, a sample-based render), say which and why.
