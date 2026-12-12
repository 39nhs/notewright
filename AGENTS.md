# notewright Claude Code plugin

A standalone Claude Code plugin: Claude writes song specs, `notewright/` compiles them, and `engine/` (a C# music engine plus a
headless renderer) renders WAV, stems, MIDI, MusicXML/PDF and Unity song folders.

## Independent project

- This project is developed **separately from the com.graze.music Unity module** (a private repository).
  `engine/` started as a copy of its runtime on 2026-10-01 and was synced once more, at the repository owner's request, to the
  Unity module's part 1 completion (2026-10-10): playback V3 there was released here as V3 and is frozen here. Code for Unity
  (components, editor tools, asset banks), real-time play (live input, MIDI devices, transport, clip launcher, recording, layering),
  game use (feature profiles, blocks, analyzer taps) was left out. VST3 hosting (instruments, inserts, presets; `engine/Runtime/Plugins/`,
  the Windows x64 worker in `engine/Native/PluginHost/`) was added back in 0.3.2 at the owner's request as a **Windows x64 only**
  feature: every other system reports it unavailable, and the skill must say so. Do not merge from or push to the Unity
  repository otherwise, and do not plan work in one repository around the other's progress; a sync happens only when the owner
  asks for one. Never copy private paths, repository names or game content from it into this public repository.
- `render --unity` writes the song.json format for the Unity package's `SongJsonBuilder`. If engine fields
  change here, say in `engine/song-json.md` which ones the Unity export cannot carry; never reference game project paths.

## Layout

| Path | Contents |
|---|---|
| `.claude-plugin/` | plugin manifest + marketplace (keep `version` in plugin.json current) |
| `skills/compose-song/` | the skill Claude follows (SKILL.md + reference/) |
| `skills/fix-transcription/` | the skill for correcting an automatic transcription (a MIDI) against the recording it was made from (SKILL.md + reference/), with its helper scripts in `scripts/`: `ear.py` (measures the recording per pitch and cell, compares it with the MIDI and with a render), `draft.py` (the self-calibrating first correction behind `ear.py draft`), `fix_template.py` (skeleton of a per-song correction script), `midi_io.py` (MIDI read/write) |
| `notewright.py`, `notewright/` | Python CLI: catalog/sfz/synthkit/additive (instruments; `additive` renders voices defined by numbers: `synth:score-*`, `instruments synth`), spec (compiler), theory + compose (keys, chords, generated parts, polymeter; the engine's MusicTheory and MusicComposeAssist in Python so specs compile without the renderer), musiccheck (music checks), midi + midiread (MIDI out/in), mml (Mabinogi / Lost Ark MML), musicxml, export, listen (reads `renderer listen` output into bars, sections, findings and a score estimate), engine (build + run) |
| `engine/Runtime/` | the music engine (C#, namespace `Graze.Presentation.Audio`): `Engine/` playback, `Mixing/` effects and automation, `Song/` song data, `Composing/` patterns and music theory; the few Unity types it names come from `engine/Stubs/UnityStubs.cs` |
| `engine/Renderer/` | headless renderer: song.json → engine → WAV + JSON report; `Analysis.cs` (bands, width, LUFS of every render; it only reads the audio), `Tempo.cs` (tempo/beat detection of a WAV), `Listen.cs` (what a WAV sounds like: feature frames, onsets with a drum guess, transcribed notes, envelope; read by `notewright/listen.py`), `Vst3.cs` scans, resolves and prepares VST3 plugins (Windows x64) |
| `engine/Native/PluginHost/` | the VST3 worker `graze-plugin-host.exe` (Windows x64, the only binary in the repository), its source, build script and license notices; rebuild with `Build.ps1` and update the SHA-256 in its README |
| `engine/Tests/`, `engine/run-tests.sh` | engine tests incl. playback fingerprints (`bash engine/run-tests.sh [filter]` on Mono, `NOTEWRIGHT_RUNTIME=dotnet` for .NET) |
| `data/registry.json` | downloadable libraries, pinned (regenerate with `tools/build_vsco2_registry.py`) |
| `examples/`, `tests/` | example specs (compiled by the tests) and Python tests |

## Rules

- **Playback versions are frozen** (`engine/playback-versions.md`): any change to how audio is produced goes behind a new
  `MusicPlaybackVersion` with its own dispatch branch and recorded fingerprints; never edit a released version's code path or
  fingerprints, never remove a version, never change `Unrecorded`. Songs users made must keep sounding the same.
- Engine and renderer changes go together with the spec compiler (`notewright/spec.py`: track keys, mixer fields), the renderer's
  `SongLoader`, `skills/compose-song/reference/spec.md`, `engine/song-json.md` and tests — a feature is finished when Claude can
  write it in a spec, `check` validates it and `render` plays it.
- Python: standard library only, 3.9+, Windows/macOS/Linux. Every CLI command prints one JSON document on stdout; progress and
  downloads go to stderr. No `bin/` folder (claude.ai cannot install plugins that have one).
  The one exception is `skills/*/scripts/`: helper scripts a skill runs directly may need numpy and scipy and print plain
  text. Their SKILL.md must say so and how to get them (ask before installing on the user's computer), and nothing under
  `notewright/` may import them or depend on those packages.
- Never commit audio samples or downloaded libraries; users' data lives in `~/.notewright` (`NOTEWRIGHT_HOME`).
  Registry instrument ids are public API: do not rename ids users may already have in specs.
- Code is licensed GPL-3.0-only (`LICENSE`); keep `license` in plugin.json and the README in line with it.
- Credit and license: keep each instrument source's license in the registry/catalog; exports carry credits.
- The renderer runs on .NET Framework (Windows), the .NET SDK and Mono (`notewright/engine.py`); all of them must render
  byte-identical audio, so engine code may not depend on runtime-specific behavior. The plugin must keep working where only
  package archives and github.com are reachable (claude.ai's default sandbox): no new download hosts without a fallback.
- Keep the README's network section current: list every host the plugin downloads from and what it writes.
- Keep the skill (SKILL.md, reference/) in sync with the CLI and spec format in the same change; keep examples rendering.
- Songs written for tests, demos, examples or listening follow `skills/compose-song/reference/styles.md`: pick a style card,
  differ from the existing examples on at least four axes, and write the card in the file's first comment line. A new example
  or doc snippet must not add another copy of an existing one's tempo, key, progression and sounds (that is how every song
  ended up as 104 BPM A minor Am F C G); values in docs are format samples.
- Songs with a tune follow `skills/compose-song/reference/songwriting.md` (plan table, hook first, lines by hand, measured with
  `check`'s `music.shape` / `music.craft`). Thresholds in `notewright/craft.py` and the tables in songwriting.md and styles.md
  change together.

## Git and checks

- Work on a topic branch (`feat/`, `fix/`, `docs/`, or an assigned `claude/` branch) and reach `main` through a PR merged with a
  merge commit; never force-push `main`. Commit messages: `<scope>: <summary>` (scopes: plugin, engine, skill, instruments,
  docs, ci, release, merge).
- Before pushing: `python3 -m unittest discover -s tests` (renders through the engine; needs the .NET SDK or Mono on
  Linux/macOS; the measurement tests of `tests/test_fix_transcription.py` are skipped without numpy and scipy, so run
  them where both are installed: CI does not install them) and, when `engine/` changed, `bash engine/run-tests.sh` on Mono and with `NOTEWRIGHT_RUNTIME=dotnet`.
  CI (`.github/workflows/plugin.yml`) runs all of them and checks that Mono and .NET render byte-identical WAVs.
- Releases: bump `.claude-plugin/plugin.json` `version` and `notewright/__init__.py` `__version__` together (a test checks;
  new playback version = MINOR) and tag `vX.Y.Z` on `main`; pushed tags
  are never moved.
- If a session may end, push work in progress and note what is left in the PR body.
