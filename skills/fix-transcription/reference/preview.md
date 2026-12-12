## Direct score preview

For a corrected score, synthesize the notes with the following command. Keep the approved sound when the user
wants a format change. Use the same master for WAV and MP3. For stems, plugins, live game playback or an existing
engine arrangement keep using the engine. Its sampler, effects and articulations can differ from this preview.

```
python notewright.py preview fixed_notes.json --song song.json --prefix mix/take1
python notewright.py preview fixed_notes.json --song song.json --prefix mix/test --reference approved.wav --reference-start 0.071 --rounds 3
python notewright.py preview fixed_notes.json --song song.json --prefix mix/replay --mix mix/test.mix.json
python notewright.py preview fixed_notes.json --song song.json --prefix mix/copy --master mix/test_master.wav --format mp3
```

Install requirements in the environment running the command. Check first and ask before installing on a user's
machine. Python 3.9+, NumPy, SciPy and FFmpeg on PATH or imageio-ffmpeg are required. The Python packages
can be installed with `python -m pip install numpy scipy imageio-ffmpeg`. Each run needs a fresh prefix.

### Set up the performance

1. Preserve the transcription and render the same list used to write the corrected MIDI. Input shape:
   `{"tracks":[{"name":"Bells","notes":[[0,2,72,100]]}]}`. Each note holds the onset in sixteenths, length
   in sixteenths, sounding MIDI key, and provenance. The last value never controls volume.
2. Set the grid in `song.json`, e.g. `{"bpm":120,"num":4,"t0":0.5,"swing":[0,0.25,0.5,0.75]}`.
   `num` counts quarter notes, `t0` is the first full downbeat in seconds. Negative cells must fit the pickup.
   Preview follows this exact timeline. Use the engine or split into constant-tempo regions for meter or tempo changes.
3. Verify names, ranges and attacks. Roles are bells, lead, guitar, piano rh, piano lh, bass, drums, pad, blip
   (also roll) and drop. For other names pass `--map roles.json`, e.g. `{"Top":"bells","Bottom":"piano lh"}`.
   The drum keys are 36, 37, 38, 39, 41, 42, 45, 46, 48, 49 and 51. Drop is a single MIDI 50 trigger with a
   built-in pitch fall. Use an explicit sampler for unsupported pitches. Keep track and event order fixed.
4. When a part changes function, add a field like `"score_roles":{"Top":{"lead":"*","blip":"8,16","pad":"9-12"}}`
   to song.json. These are inclusive 1-based note-on bars. A specific range wins over the default.
   Keep ranges disjoint. Confirm the returned voice counts. A track label alone cannot identify the recording's instrument.
5. Use `--profile aoharu` only for the original 101-bar reference edit (180 BPM, 4/4, t0 0.071 s).
   It selects rolls at 32/84/100, pad at 33–52, drops at 33/101, swells, changing hit levels and the long ending.
   The default standard profile keeps these bar numbers out of other songs. Both use per-note synthesis, seeded
   noise per hit, split guitar and piano panning, a generated stereo room response, cross-channel delays and soft saturation.

### Measure, adjust, verify

- Name the right reference. For notes and timing use the recording. For tone or balance use the preview the user
  chose. With no reference, render the default, inspect its levels and request specific feedback only if necessary.
  Do not infer listening from a file name. If audio playback is unavailable, report the measurements as such.
- Set both corresponding downbeats. The reference defaults to song t0. For a reference starting on beat one use
  `--reference-start 0`. The output retains song t0, even for a pickup. Compare matched passages and inspect
  `remaining_seconds` and silent bars. Resolve offsets, missing parts or tempo drift before treating differences as mix issues.
- Start with `--reference approved.wav` (zero trials). Read the JSON manifest and the worst bars in
  `.comparison.json`. Check individual pitches, repeated passages and attacks separately before editing notes.
  `--rounds 3` tries up to three individual changes, re-synthesizing and comparing each to the same reference.
  It proposes small changes to four-bar or overall level, bass, treble and stereo spread, skipping manual settings.
  It stops for internal silence mismatches. Fix unmatched tails and instrumentation separately.
- A trial needs a lower mean error on the same active bars. The heuristic combines level and relative band errors in dB,
  side-share error in percentage points / 10 and 12 times envelope distance. It is useful only within the same comparison.
  It cannot judge musical quality, repair notes or prove instrument identity. Inspect individual bars even if the mean improves.
- For stubborn differences edit a copy of the accepted `.mix.json` and pass it via `--mix`. Change one factor at a time.
  For example `[{"track":"Top","bars":"9-12","gain_db":-1.5,"pan":0.2,"send":0.15}]`.
  Missing track or bars selects all. Later rows override the same control on matching onsets.
  `gain_db` is -24..12, `pan` -1..1, `spread` 0..2 times pan, `send` 0..1, and `gate` 0.1..2 times
  melodic held duration. `low_db` and `high_db` are -6..6 around 150 and 4500 Hz.
  Verify a weak bass with isolated bass and kick first. Compare chord attack and release for muddy guitar, hat
  attacks for dull treble, and stereo width for crowded piano. Check a different section for regressions.
- Resume from the last completed prefix. Retain inputs, map, profile, chosen reference, `.mix.json`, manifest,
  comparison, and master. Check note count, hashes and trial decisions. Reuse `--master` with its original
  adjacent manifest for new formats, or pass `--mix` for another synthesis. Keep profile and map consistent.
  A 44.1 kHz stereo 16-bit master feeds both the 24-bit PCM WAV and 224 kbps MP3 at -2.5 dB.
  The WAV container adds no source precision. Preserve software versions for exact reproduction.
