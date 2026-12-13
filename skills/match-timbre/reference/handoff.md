## Offline synthesis contract for a future real-time implementation

The scope here ends at the offline preview. Preserve the existing playback path when evaluating a port.
Use the exact equations in `skills/fix-transcription/scripts/preview_voices.py` (tone and drum) and `preview.py` (voice_note, synthesize).
The fit itself stays offline. Consume the selected `roles.json` and `mix.json` only after the checkpoint
phase is complete. The proposed values in the report can include rejected changes.

### Signal chain and units

- MIDI pitch p gives f = 440 × 2^((p−69)/12) Hz. At sample i use t = i / 44100 seconds and
  a = f × t cycles. The Python sin helper uses cycles. A C# Math.Sin call needs radians, 2π times cycles.
  Preserve onset rounding and event order. The fourth note field records provenance and does not set gain.
- Partial strength defaults to 1. Multiply each designated higher component before distortion. Detune
  defaults to 1 and replaces each marked unison ratio r with 1 + (r−1) × detune. Preserve the central
  oscillator. Noise scales drum noise before the high-pass filter, leaving the tonal component alone.
- Bells use stretched components 2.006, 3.992 and 5.42, a detuned fundamental and individual decays.
  Lead uses seven harmonics and two unison voices with 5.3 Hz vibrato. Rhythm guitar sums twelve harmonics
  before tanh at drive 1.7. Piano uses eight partials with stiffness and per-partial decay. The left and
  right hands use the same oscillator. Bass saturates a five-component sum. Pad mixes three fundamentals
  and a second harmonic. Blip uses a short pitch sweep and a second harmonic. Drop uses a fixed interpolated
  frequency curve, integrated to phase, with its own level curve. Do not add a second pitch bend.
- Drum voices use dedicated key recipes. For exact offline comparisons retain the seeded NumPy generator
  and draw order, including room impulse generation. System.Random will produce different samples.
  For cross-language tests use fixed noise buffers or compare envelopes and spectra with a declared tolerance.
- After the voice envelope apply 1−exp(−1000 × t / attack_ms) when attack_ms > 0, then
  exp(−t × damping) when damping > 0. A zero value bypasses that stage. Track gain, pan (square-root law)
  and room sends follow the voice. Accumulate in stereo float32, apply the stereo room, cross-channel
  taps at .25/.5/.75 s and soft saturation 0.96 × tanh(1.65 × mix). The last second fades out.
  Compare the internal 16-bit master before the additional −2.5 dB export gain.

### Verification order

1. Run test_match_timbre.py and test_preview.py. Start with an isolated fixed-pitch note, then a note with
   each new control, then drums, then the combined preview. Use the standard profile. Save the superseded
   and selected settings separately. Include a rejected trial and a resumed job in integration checks.
2. Compare identical render grids with compare_wav.py. Check one-sided silence, pitch, RMS, attack, high-band
   share, stereo energy, end time and tail. Verify the zero-adjustment path preserves previous previews.
3. For a real-time implementation, prepare parameter blocks, oscillator state and response buffers before
   entering the audio callback. Test allocation counts, peak voice count, sample-rate conversion, block
   boundaries and sustained notes. Exercise editor save/reload, runtime playback and offline export on the
   same score before making any equivalence claim.
