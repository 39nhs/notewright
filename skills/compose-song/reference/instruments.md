# Instruments

All commands: `python3 "${CLAUDE_PLUGIN_ROOT}/notewright.py" instruments <action> ...`

| Action | Example | Does |
|---|---|---|
| `find` | `find warm pad`, `find drums --kind drums` | ranks every known instrument by id, name, tags and synonyms (piano→keys/upright, 808→sub/bass, …) |
| `list` | `list --installed`, `list --kind drums` | all instruments (`status`: installed or available for synthesis or download) |
| `info` | `info vsco2:harp` | regions (key ranges, root keys, sample files) and license |
| `fetch` | `fetch vsco2:harp vsco2:timpani [--velocity 64] [--all-layers]` | generates Orchard locally or downloads a library on first use |
| `scan` | `scan "D:/Samples/MyPiano" --name mypiano` | registers instruments found in a folder on this computer |
| `add` | `add local:boom D:/one-shots/boom.wav --root C2` | registers one WAV played chromatically from `root` |
| `synth` | `synth my-key key.json` | makes an instrument from a voice written as numbers (below): no recording needed |
| `remove` | `remove local:mypiano/rhodes` | forgets a scanned/added/downloaded instrument (files stay) |

## Orchard

New templates use `orchard:<slug>`. A voice is generated from equations and seeded noise in a separate Python
process on the first check, render or explicit fetch. No recording, VST or sample server is required. The generator
uses the same Python interpreter as the CLI. See the skill for NumPy and SciPy setup.
The generated mono PCM and SFZ maps live in `NOTEWRIGHT_HOME/libraries/orchard-v1/<slug>/`.
A cache hit only needs the standard library. Use `check --no-fetch` to prohibit new generation.
`new --original-sounds` keeps the original template sounds. Explicit `synth:`, `local:`, SFZ and VSCO IDs still work.
Search rankings can change, so save explicit IDs.

Use `instruments find piano` or `instruments info orchard:studio-kit` even before synthesis.
The full machine-readable list, ranges and key maps are in [orchard.json](../../../data/orchard.json).
Melodic voices use all velocity layers by default on playback V3. Keep zones enabled.
Most split at MIDI 80. Willow piano splits at 69 and 94, Linden cello at 73.
For held notes, watch sample_seconds. The finite samples have no sustain loop.
Use `orchard:willow-piano` and `orchard:linden-cello` for a chamber duet, `orchard:tine-ep` for soft comping,
`orchard:clean-guitar` and `orchard:finger-bass` for a band, or `orchard:cloud-pad` and `orchard:silk-lead`
for soft electronic lines. Select by role, register and genre.

**Drums** use one-shot playback. Leave release at 8 seconds. Short MIDI notes still allow cymbals to ring.
`studio-kit`, `break-kit` and `night-kit` have the same 54 keys with different brightness and decay.
The kit suffixes below belong to these three sets. Consult `info` for the separate `world-kit` and `circuit-kit` maps.
Imported MIDI uses `gm-kit` for keys 35–81, keeping bongos and congas distinct from alternate cymbal hits.

| Sound | MIDI keys | Playing guidance |
|---|---|---|
| Closed hat | 42 / 60, soft 61 / 62, accent 65 | Alternate the two strikes. Vary dynamics on weak subdivisions. |
| Half-open, open, foot | 63 / 64, 46 / 82, pedal 44, foot splash 66 | No automatic choke groups. Use 67 before a quick close. |
| Ride | bow 51 / 68, soft 69 / 70, tip 84 | Leave space in the hat line while the ride leads. |
| Ride accents | bell 53 / 71, soft bell 72, edge 59, wash 73, choke 77 | Reserve bell strikes for accents. |
| Crash | 49 / 57, soft 74, dark 76, short 83, choke 75 | Choose a tail that clears the next phrase. |
| Other metal | china 52, splash 55, reverse 81 | Mark a fill or transition. |

For a model without audio input, inspect the kit's key map, the rendered song's zones and note counts, and the
level and high-band reports from `render --listen --stems`. Compare phrases at equal loudness and report what was
measured. Avoid repeated identical hits on every subdivision. No automatic round robin is applied.

### Electronic bass

These are original oscillator models. Style names describe the intended sound. There are no sampled commercial kits.
Use `instruments find 808` or `instruments info orchard:drill-808`. The default choice for `808` is
`orchard:trap-808`. All ten are pitched, with MIDI keys 22–57, a dynamic split at velocity 80, and a Bass track by default.
Use F♯1 (MIDI 30, about 46 Hz) to compare the tuned kick against the long kick at **drum key 35** of
`orchard:circuit-kit`. The two key numbers have different meanings.

| Instrument ID | Sound and use | Glide |
|---|---|---|
| `orchard:boom-808` | Long round kick, natural decay. Give it room before retriggering. | off |
| `orchard:clean-808` | Smooth sine body with minimal harmonics. | off |
| `orchard:trap-808` | Rounded drop, audible upper harmonics for a small speaker. | 72 ms |
| `orchard:spinz-808` | Shorter bounce and a saturated attack. | 56 ms |
| `orchard:zay-808` | Short, clipped attack with quick harmonic decay. | off |
| `orchard:drill-808` | Sustained low notes and long legato slides. | 148 ms |
| `orchard:phonk-808` | Clipped midrange with a separate fundamental. | 49 ms |
| `orchard:hardstyle-kick` | Knock, brief dip and a distorted pitched tail. | off |
| `orchard:future-bass` | Gentle attack and moving upper partials. | 64 ms |
| `orchard:breakcore-bass` | Fast beating harmonics under breaks. | 38 ms |

Choose one preset as the low-end anchor. Keep kick and sub on separate tracks if adding drums.
Overlap consecutive notes slightly for a slide. Separate them to retrigger the pitch drop and the attack.
Track `glide` is in seconds and overrides the preset, including zero.

These IDs set a **track** low shelf at 180 Hz with +2.92256 dB (deep-bass amplitude ×1.4). It is applied in
Notewright after sample playback. Loading just the SFZ in another sampler omits this track EQ and glide.
To compare dry, set `"effects": {"EqLowDb": 0}` on that track. Explicit mixer fields win. Keep the same master
gain across both passes. Independent loudness normalization or limiting can reduce the audible difference.
Compare 30–100 Hz RMS in matching passages and check true peaks. Treat the factor as an amplitude target, not a
perceptual loudness guarantee. The original sub, Reese, existing drum kits and master retain their own settings.

## Sources

**Built-in synths** (`synth:`, generated on first use, CC0): `sub-bass` (808-style sine), `saw-bass`, `saw-lead`,
`square-lead`, `pad` (detuned saws, soft), `epiano` (FM), `organ`, `bell` (FM), `pluck` (Karplus-Strong, guitar/harp-like),
`piano-synth`, and `drum-kit` on General MIDI keys (kick 36, rim 37, snare 38, clap 39, toms 41/45/47/50, closed hat 42,
pedal hat 44, open hat 46, crash 49, ride 51). Good for electronic, lo-fi, game and chiptune-adjacent styles.

**Score voices** (`synth:score-*`, generated on first use, CC0): a matched set for hearing a score back, levels already balanced
against each other — `score-lead` (driven, vibrato), `score-guitar` (driven fifth-friendly guitar), `score-piano`, `score-bass`,
`score-bells`, `score-pad`, `score-blip` (short digital blip), `score-drop` (a falling effect) and `score-kit` (kick 36, rim 37, snare 38,
clap 39, toms 41/45/48, hats 42/46, crash 49, ride 51). Sketch sounds: for a finished song prefer recorded instruments or the engine's
synth.

**The engine's own synth** (playback V3, no samples): `{"synthPreset": "<name>"}` in `instruments` — `Saw lead`, `Square lead`,
`Pluck`, `Warm pad`, `Sub bass`, `Acid bass`, `Brass`, `Bell keys`, `Noise sweep`, `Jazz organ`, `Jazz organ perc`, `Rock organ`,
`Gospel organ`, `FM e-piano`, `FM bell`, `FM bass`, `Wavetable pad`, `Wavetable vox`, `Init` — or `{"synth": {...}}` with your own
settings (see spec.md). Unlike the sampled `synth:` instruments it has filters with envelopes, LFOs, unison and real organ/FM
tones, and `automation` can sweep its `brightness` (filter) and `modulation` (LFO depth).

**Your recordings** play as `audio` clips on a track (spec.md, Playback V3 features): loops, vocal takes, sound effects.

**VS Chamber Orchestra 2 Community Edition** (`vsco2:`, CC0 1.0 — public domain, credit appreciated: "VSCO 2 CE by
Versilian Studios"). 67 instruments: string sections (violin, viola, cello, contrabass: sustain, vibrato, tremolo, pizzicato,
spiccato), solo violin, woodwinds (flute, piccolo, oboe, clarinet, bassoon), brass (french horn, trumpet, trombone, tuba, with
mutes), harp, upright pianos, organ, glockenspiel, marimba, xylophone, tubular bells, timpani, orchestral percussion kit.
Downloads are per sample from a pinned commit, one velocity layer (default 100) and the first round robin, so an instrument
is typically 1–30 MB. `--all-layers` downloads every layer and round robin.

**Velocity layers.** By default a song plays one layer of a sampled instrument (`velocity` picks which, default 100): a note's
velocity changes only its level, not its tone, so a soft note on a loud layer sounds like a loud note turned down (a piano turns
"brittle"). `{"use": "<id>", "layers": "all"}` (playback V3, melodic tracks) makes every velocity layer of the key zones the
song uses a zone of its own: soft notes play the soft recordings, loud ones the loud. Registry instruments then download all
their layers once. The first round robin of each layer is used. Without `layers` a song renders exactly as before.

**Free sample instruments in the registry** (`instruments fetch <id>` or the id in a spec: downloaded once as an archive,
checked against a pinned SHA-256 and unpacked into `~/.notewright/libraries/`; `.7z` archives need 7-Zip on the PATH or
`pip install py7zr`). Say the download size before fetching a big one:

| Id | Instrument | License | Download |
|---|---|---|---|
| `salamander:grand-piano` | Salamander Grand Piano V3 (Yamaha C5), A0–C8, 16 layers | **CC BY 3.0: credit "Salamander Grand Piano by Alexander Holm"** | 489 MB (archive.org) |
| `fingerbass-yr:finger-bass`, `pickedbass-yr:picked-bass` | electric bass, fingers / pick | CC0 | 5 MB each |
| `eguitar-fsbs:clean` | clean electric guitar, bridge pickup | CC0 | 5 MB |
| `emilyguitar:basic`, `:clean`, `:three-voice`, `:five-voice`, `:chords`, `:chords-wide` | Karoryfer Emilyguitar (electric; chords on key switches) | CC0 | 103 MB |
| `meta-steel-guitar:steel-guitar` | acoustic steel-string guitar (layers differ in tone) | CC0 | 663 MB |
| `muldjordkit:kit` | acoustic drum kit | **CC BY 4.0: credit "MuldjordKit by Lars Muldjord / DrumGizmo team"** | 234 MB |
| `worldpercussion:percussion` | cajón, bongos, congas, shakers, tambourine, claves, castanets, maracas, darbuka (keys 48–71) | CC0 | 9 MB |
| `rockorgan:organ` | tonewheel organ (setBfree emulation) | CC0 | 13 MB (freepats.zenvoid.org) |

**The user's computer** (`local:`):
- **SFZ** instruments (`.sfz` with WAV, FLAC or OGG samples): key ranges, root keys, velocity layers, volume, envelopes and default
  key switch are read, with ARIA's `#define $VAR value` and `#include "file"` (files an SFZ includes are parts of it, not
  instruments of their own). FLAC and OGG samples are converted once to WAV in `~/.notewright/converted/` (the originals are not
  touched); this needs the `soundfile` Python package or ffmpeg, and `scan` says so when neither is there.
- **Note-named WAV sets**: files whose names contain a note (`Piano_C4_mf.wav`, `strings-A#2.wav`, `A0v1.wav`, `C4v16.wav`)
  become one multi-sample instrument per folder; velocity words (`pp`…`ff`, `v1`…, the number after the note in `C4v16`) become
  layers.
- `scan` lists in `warnings` what it could not use: samples an SFZ names but that are missing (with the count and where it
  looked; if the same file names sit elsewhere under the SFZ's folder, as when an archive unpacks one level off, it uses those
  and says so), FLAC/OGG samples (convert to WAV), and pedal-noise regions played by a controller (`on_locc64`, skipped). WAVs an
  SFZ names are never registered again as one-shots of their own.
- **Licenses:** `scan` reads `LICENSE`/`README`/`COPYING` files next to an instrument and above it, and an SFZ's top comments,
  for CC0, CC BY, CC BY-SA, CC BY-NC, GPL or MIT and a copyright or "by" line. Unknown stays "see the library's own license":
  check it yourself before publishing. `check` warns when the song uses an instrument whose license asks for credit, and
  `render --credits` writes `CREDITS.md` with every instrument's license and credit line.
- **Drum one-shots**: files named like kick/snare/hat/clap/crash/ride/tom/shaker… become a kit on GM keys. One-shot kits (and
  SFZs with `loop_mode=one_shot` and no `ampeg_release`) get an 8 s release, so a cymbal on a 16th note still rings to its end;
  a track's `release` overrides it. There are no choke groups: an open hat is not cut by the closed one.
- Other WAVs become one-shot instruments (root C4; change with `add … --root`).
- A **graze `Instruments~` library** (sessions/*.json + samples/) from com.graze.music: each recorded instrument with its root key.

**VST3 plugins work only on Windows x64**: there, `plugins` lists the installed ones and a spec uses them as
`{"vst3": "<name>"}` instruments and `inserts` effects ([spec.md](spec.md#vst3-plugins-windows-x64-only)). **On macOS, Linux, the
claude.ai/Cowork sandbox or any other system VST3 cannot be used**, and **AU/AAX plugins and Kontakt libraries cannot be loaded
anywhere**. Ways around it:
1. Render the plugin's notes to WAV in a DAW — one note every few semitones (e.g. every minor third, C1–C7), named
   `<Name>_<Note>.wav` — and `scan` the folder; or
2. Convert the patch to SFZ + WAV with a sampler or converter that exports SFZ, then `scan` it; or
3. Use the MIDI export and play it through the plugin in a DAW.

## Voices defined by numbers

`instruments synth <id> <voice.json>` renders an instrument from a list of partials and an envelope and registers it as `local:<id>`.
Use it when the user describes a sound nobody has a sample of, or wants an instrument free of any recording's license. Changing the JSON
and running it again makes new files; songs rendered before keep theirs.

```json
{"description": "soft key", "tags": ["keys", "soft"],
 "partials": [[1, 1, 0.9], [2, 0.35, 0.5], [3, 0.12, 0.25], [4.1, 0.05, 0.08]],
 "unison": [[0.9985, 1], [1.0015, 1]], "attack": 0.004, "decay": {"tau": 0.8, "fast": 0.08, "fastShare": 0.3, "highs": 900},
 "seconds": 3, "release": 0.4, "range": [36, 96], "every": 3}
```

| Field | Meaning (times in seconds; a tau is the time to fall to 1/e) |
|---|---|
| `partials` | rows `[ratio to the note, level, tau]`; without a tau the partial does not fade by itself. Ratios off the whole numbers sound like bells or bars |
| `harmonics` | `{"count": 12, "rolloff": 0.9, "even": 0.7}`: partials 1..count at 1/h^rolloff; a low `even` sounds hollow |
| `stiffness` | string inharmonicity, 0.00003 for a piano |
| `unison` | detuned copies `[ratio, level]` |
| `drive` | saturation before the envelope: 1 warm, 5 a distorted guitar |
| `attack`, `decay`, `shape` | rise; `tau` with an optional `fast` part (`fastShare` of the level) and `highs` (high notes fade faster); or a drawn envelope `[[second, level], ...]` |
| `vibrato`, `sweep`, `glide` | `{"hz", "depth", "delay"}`; pitch falling onto the note `[[cycles, tau], ...]` (drum heads); drawn pitch `[[second, ratio], ...]` |
| `noise` | `[{"highpass": 1300, "level": 0.25, "tau": 0.05}, ...]` |
| `seconds`, `release`, `range`, `every` | length, release, lowest and highest key, semitones between rendered keys |
| `keys` | a drum kit instead: `{"36": {"name": "kick", "pitch": 56, ...}, ...}`, one voice per General MIDI key with a fixed `pitch` in Hz and its own `level` |

A mistake in the JSON is answered with the field and what it should be. Keep peaks apart by `level`: the pieces of a kit share one scale.

## Shouts (vocal ad-libs)

The "hey", "let's go" and "come on" in dance music mostly come from sample packs. Many commercial packs allow use in songs but
not redistributing the samples, so a song folder or a game cannot ship them. A CC0 set: **Producer Space — Dance Vocal Shouts
1 and 2** (WAV 24-bit 44.1 kHz, about 275 shouts, 48 MB: Hey, Go, Let's Go, Come On, Here We Go, Drop, Oh, Yeah, Everybody,
Turn it Up, counts One–Ten, Here Comes the Drop, Are You Ready for This; high and low voices mixed; pack 2 has some
profanity) from https://archive.org/details/producer-space-cc0-sample-library (license: https://producerspace.com/license).
Download only those two pack folders, and only on the user's computer with their go-ahead.

- **Use them as `audio` clips** on a track named `shouts` (not vox/vocal, so `check` does not take it for the tune). Trim the
  silence and match the peaks first: the files range from −0.1 to −15 dB.
- **Put the strongest syllable on the beat,** not the file's start: "let's GO" starts its GO about 0.3 s in. Measure where the
  loudest syllable begins and start the clip that much earlier (`"beat"` a little before the target, or `"sourceStart"` past
  the breath). One-syllable shouts (hey, go) start 0.01–0.05 s in.

| Where | What | Note |
|---|---|---|
| the silent beat at the end of a build | "here we go", "let's go" | the strong syllable on the silent beat or the drop's first beat |
| the bar before a stop | "here comes the drop" | "drop" on the beat |
| the last four beats of a build | "one, two, three, four" | one a beat, louder each time |
| a breakdown | "are you ready for this" | once, with a reverb send |
| drops and choruses | "hey" | with the clap/snare (beat 3 in half time, 4 in four on the floor), **only in the last bar of a 4-bar line**; in the last chorus on 2 and 4 of that bar |
| line ends, a section's first beat | "oh", "yeah", "come on", "go" | once in 4–8 bars |

- **Level:** shout peaks 2–3 dB under the drum peaks; a repeated "hey" at `gainDb` well below the one before the drop.
- **Sparingly:** a shout announces something (a drop, a count, a breakdown line, a section's first beat). A "hey" every bar
  becomes part of the drum kit and stops sounding like an ad-lib: once per four bars, about 10–25 in a two-minute song, none in
  verses or quiet sections, different words per section.
- **One voice per song:** the high or the low voice; cute songs the high one, hardcore and hip-hop suit the low one too.
- Credit the pack when delivering (CC0 needs no credit, but say where the voices came from). There are no pitched vocal chops
  in these packs: `Wavetable vox` short notes stand in.

## How instruments map to the engine

The engine plays one sample per part, pitched from its root key. A track becomes one engine part per **sample zone its notes
use** (the region whose key range contains the note) — at most `splits` per track, and 32 parts per song. When there are
more zones than allowed, the least used are merged into their nearest kept zone (that sample is pitched further). Drum tracks
use one part per drum sound played; a sound missing from the kit falls back to a close one (e.g. pedal hat → closed hat) with a
warning. Each zone's SFZ `volume` is applied as gain; amounts above 1 go to the track's output stage automatically.

Licenses: always tell the user which sources a song uses. `render --unity` writes `CREDITS.md` with them.
