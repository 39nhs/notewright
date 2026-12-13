---
name: match-timbre
description: Estimate instrument families from aligned audio and score notes, optimize synthesis parameters against a reference WAV, or resume a timbre fit (음색 추정, 원곡 악기 맞추기, 합성 최적화, 이어서 작업). Use fix-transcription for wrong notes or timing and compose-song for writing or mixing an arrangement.
---

# Match the instruments in a score preview

Invoke this skill for a request to identify or match the sound of the instruments. For a recording without
aligned notes, first use [fix-transcription](../fix-transcription/SKILL.md) to prepare the score and grid.
For a file format change reuse the [saved master](../fix-transcription/reference/preview.md).

Run the commands below from the song folder. If the user says to continue, look for checkpoint.json first.
Use the same command with --resume when it exists. If the plugin root variable is unavailable, replace it
with the plugin folder. For exact synthesis formulas and a porting checklist, see [handoff](reference/handoff.md).

## Match timbre and resume a fit

Use a WAV plus the aligned score to rank matching preview voices and fit their synthesis controls. Keep pitches,
lengths, onset cells, track order and labels intact. Recordings with overlapping parts can have several plausible
answers. Report estimates as candidates, especially when working from measurements alone.

### Before fitting

- Use the original recording when the goal is its tone. Use an approved preview when reproducing that mix.
  Keep the reference fixed. Request an isolated stem only if available and useful. Never send the audio elsewhere.
- Start from the same fixed_notes.json and song.json as direct preview. Each note holds onset cell, duration
  in cells, MIDI key and provenance. One beat has four cells. The grid uses bpm, num, t0 and optional swing.
  Split tempo or meter changes into constant sections. Verify downbeats before matching.
- Requires Python 3.9+, NumPy and SciPy. Check availability and ask before installing on a user's machine.
  The install command is `python -m pip install numpy scipy`. Preview exports additionally need FFmpeg or
  imageio-ffmpeg. The fitter works from a mono or stereo WAV and resamples internally to 44.1 kHz.

### Run and continue

```
python "${CLAUDE_PLUGIN_ROOT}/notewright.py" match-timbre ref.wav fixed_notes.json --song song.json --out fit --steps 2
python "${CLAUDE_PLUGIN_ROOT}/notewright.py" match-timbre ref.wav fixed_notes.json --song song.json --out fit --resume
python "${CLAUDE_PLUGIN_ROOT}/notewright.py" preview fixed_notes.json --song song.json --map fit/roles.json --mix fit/mix.json --prefix out/fit --reference ref.wav
```

1. For an uninterrupted run omit `--steps`. For a time-limited run stop after N additional steps with `--steps N`.
   A step is a track estimate, a synthesis parameter sweep, or a full render check. If interrupted, restart with
   the same arguments plus `--resume`. Leave off the step limit to finish. The last unfinished step runs again.
2. Use a new output directory for a new job. Keep its `checkpoint.json` with the input files. It is replaced
   atomically after each step. Resume verifies hashes of the score, grid, WAVs and analysis code, the environment,
   voice locks, refinement count and reference offset. If they differ, preserve the old fit and choose a new output.
   Use one writer per output directory. Do not edit the checkpoint.
3. The first full downbeat in the WAV defaults to song t0. Override it with `--reference-start S` on both
   fitting and preview. Supply a stem with `--stem "Track Name=part.wav"` for each part that has one.
   Stems must share the mix time origin. They guide the per-track fit. The final decision uses the full mix.
4. Set known voices with `--map locks.json`, e.g. `{"Kick and hats":"drums","Keyboard":"piano lh"}`.
   A lock fixes the instrument family and permits parameter tuning. Name percussion explicitly. Drums and the
   MIDI 50 drop are special roles. Tracks with explicit song.json score_roles keep their section settings.
   Standard preview is used throughout. Keep a previously approved special performance profile for exact reproduction.
5. Read the returned phase. Only render when it says `complete`. If `verification.check_alignment` is true,
   inspect silent bars, leading space, missing parts and tempo drift. Correct the input before a fresh fit.
   A matched voice is an approximation within this synthesizer. For uncertain parts use a stem or a manual lock.

### Interpret the result

- `report.json` contains the baseline, per-track ranked candidates, timing evidence, held-out trials, proposed
  settings and the selected result. Unknown melodic names start from piano. The family search covers bells,
  lead, guitar, piano, bass, pad and blip. Piano hands share a voice. The explicit drum kit and drop stay fixed.
- `roles.json` and `mix.json` are the settings to use. A proposal can improve isolated notes and still be rejected
  when the full mix gets worse. Avoid copying unverified estimates from stdout into the final render.
- Each track uses up to 12 relatively exposed onsets spread through the song. Four windows from 0 to 285 ms
  measure channel power near the first nine harmonics, or in five bands for percussion. The distance is one
  minus the dot product of square-root normalized energy profiles. Lower is closer. A small margin, few usable
  examples or strong overlap argues for keeping the prior. Under four examples there is no parameter sweep.
  Every third example checks proposed changes separately. This is an internal check, not a calibrated probability.
- Full renders compare matched bars after room sends, delays and saturation. `--refine 2` is the default.
  Use 0 to skip extra whole-song proposals or up to 4 for further trials. Changes require a drop of more than
  0.005 in the preview comparison loss with the same silence masks. This criterion applies only within a pair
  of aligned files. Report any remaining weak spots, timing uncertainty and rejected changes.
- For manual fine tuning, change a copy of the selected mix. A row can contain `partials` (0.2–3, multiplier
  on higher partials), `detune` (0–2, scales unison offsets), `attack_ms` (0–100, extra rise time constant),
  `damping` (0–15 per second, extra decay rate), and `noise` (0.1–3, drum noise multiplier).
  Only controls supported by that oscillator affect its sound. These settings belong to the offline preview.
  Retain the manifest, report, map, mix and reference identity for the next session.
