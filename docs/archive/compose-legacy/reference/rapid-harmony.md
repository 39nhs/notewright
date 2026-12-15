# Fast harmonic rhythm and reharmonization

Use this for explicitly rapid changes or dense reharmonization. For a different route under the same melody,
use [phrase alternatives](styles.md#74-phrase-alternatives) first and keep the harmonic rhythm steady.
A request like "화성이 휙휙 바뀌는 난잡한 곡" calls for audible harmonic motion. A genre name alone
does not prescribe it. Keep exact reference passages or user-specified chords intact unless asked to reharmonize them.

## Decide what stays still

1. Mark the hook's entrances, held notes, rests and destination. In a revision keep the approved lead and groove. During
   new composition sing or tap a short memorable line over just two anchor chords before filling the space. Avoid chasing
   each new chord with a scale run or an ascending triad. Let one lead note change function across several chords.
2. Count in **quarter notes**. A starting option for a busy four-bar 4/4 phrase is 8–12 audible harmonies in 16 beats.
   A hectic burst can put four changes in one bar, or two on the last beat. Keep at least one landing long enough to hear.
   Try an uneven distribution such as 1 / 3 / 4 / 2. If the user requests sustained chaos, chain contrasting bursts,
   overlap the next phrase and keep the pulse or a recurring motif as the point of recognition.
3. Sketch three routes to the same landing. One can move an inner voice, one can change tonal centre, one can take a
   detour around the cadence. Pick a route by singing the unchanged melody over it. A simple melody and busy harmony
   can coexist. Preserve the drum grid unless the brief calls for a rhythm change.
4. Map each event in the plan as **beat, chord, bass, sustained melody note and role, moving voice, next target**.
   Put a real instrumental part behind each change. Check the sounding bass including any sustained sample tails.

## Build the route backwards

| Sound wanted | How to write it | What to hear at the join |
|---|---|---|
| One pitch keeps changing under the hook | Hold E♭ and G. Move another voice B♭–B–C–D♭ under a held E♭. In `Eb Ebaug Eb6 Eb7` the B is spelled C♭ for the augmented fifth. Omit the fifth in the last two voicings if it obscures the line. | E♭7 wants A♭. Let G rise to A♭ and D♭ fall to C. The hook E♭ becomes the fifth of A♭. |
| Briefly tonicize a minor chord | Target Fm. Put C7♭9 before it and Gm7♭5 before that. | E goes to F, B♭ to A♭, D♭ to C. Hold C in the tune or give the altered ninth a clear exit. |
| A sudden change of direction | Substitute D♭7 for G7 on the way to C. Use D♭–C in the bass. | The shared tritone F and C♭ (B) resolves to E and C. Check a held G in the tune as a possible sharp eleventh. |
| Borrowed colour | In C try Fmaj7 → Fm6 → C/E, or Fm7 → B♭7 → Cmaj7 for a backdoor cadence. | In the first route let A–A♭–G happen inside the harmony. In the second, A♭ moves to G and F to E. |
| A chromatic approach | Approach Dm with C♯dim7. Use C♯–D and B♭–A around a common E or G if it fits the next voicing. | Resolve E to F or keep it as the ninth of Dm9. Treat a diminished chord as a route to a named target. |
| A cut to another key | Hold G across Cmaj7 and E♭maj7. Confirm E♭ with Fm7–B♭7–E♭maj7, then find a pivot back. | Distinguish a brief borrowed chord from a new centre. Mark `keys` when the centre actually settles. |
| Evade the first landing | In C send G7 to Am, then turn A7 toward Dm. Move the return earlier or later on the repeat. | Keep B→C, F→E across the deceptive cadence. Let the next dominant change C to C♯. |

These are moves to combine, transpose and shorten. Change the route on a reprise. Do not require every phrase to use
an outside chord, a new key or the same sequence. In a busy passage [styles.md §7](styles.md#7-harmony-families)
provides diagnostics. A chromatic line, pedal or linked dominants can span sections. Explain intentional exceptions.

## Make the harmony audible

- Put the bass in its own register. Put the third and seventh in the middle and give a separate player the changing
  colour note. Retain common tones, move the other voices as little as the line allows, and use contrary motion against
  the lead. For very short chords play a shell or a pair of guide tones. Omit doubled roots and fifths first.
- When the bass is locked, try an upper structure over the pedal or an inversion that contains the existing bass.
  If a substitution needs a different bass, preserve its rhythm and change pitch only if allowed. Remove stale pad
  notes, check for an exposed minor ninth on a strong beat and plan the resolution of any intentional rub.
- A single chromatic line can use repeated attacks in one register. Do not force a new syllable, drum hit, bass attack
  or rising arpeggio on every change. Leave room for anticipation across bar lines.
- When chords move quickly, connect them with held common tones and small inner-voice changes. Check whether
  the hands or instruments together still spell one looping broken chord. Apply the
  [broken-chord review](songwriting.md#broken-chord-review) before rendering.
- For melody complaints, inspect both the lead and answers. Mark repeated runs of three adjacent scale steps in one
  direction and streams of chord tones. Rewrite the phrase around a repeated pitch, rest or longer arrival where needed.
  These are listening prompts, not a ban on passing notes. Preserve effective rhythm parts.

## Encode and verify

From the plugin root run `python3 skills/compose-song/scripts/style.py draw --rapid` for three treatments. Keep the
seed, flag and direction code together. For a locked melody add `--lock hook`, for a locked groove add `--lock pulse`.
On a revision use only the harmony suggestions. With locked harmony skip rapid mode unless a new harmonization is authorized.

This four-bar test starts with a chromatic line, takes a secondary ii–V into Fm and returns to E♭. It is a timing example.

```sh
python3 skills/compose-song/scripts/style.py harmony "Eb Ebaug Eb6 Eb7 | Abmaj7:2 Gm7b5 C7b9 | Fm9:2 Bb7:2 | Ebmaj9:4" --per 1 --beats 16
```

Expect `fits=true`, 10 sonority events, 7 root events. The first chord counts. Repeated identical pitch sets do not
increase the sonority count. Inversions alone change the bass count. Enharmonic spellings are normalized. Read `shared`
for potential held notes. The tool inspects a written chart. It cannot establish what a render sounds like.

- In a section's play entry use the same chord string with `"per": 1` and a playable `range`. With that setting
  `:0.5` occupies half a beat, `:2` two beats. Vertical bars are visual. Check the **sum** against the phrase before
  automatic looping or clipping. For changing meter use the actual beat sum. Use `--key "Eb major"` for numerals.
- To guarantee an inner line, write its notes by hand. For hand-voiced parts add matching top-level `chords` events
  at absolute beats for analysis. Metadata alone plays nothing. Some extensions simplify in engine metadata while the
  generated notes retain them. Verify the thirds, sevenths and moving voice in the score.
- Run `check` and inspect `music.shape` and chord warnings. Compare melody alone, bass plus guide tones, then the full
  mix with `render --stems --listen`. For a revision compare the same bars at matched loudness. Report which notes
  were held, where the detour resolved, and any remaining clashes. Never reward density alone.
