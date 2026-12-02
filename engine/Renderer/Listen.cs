using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Graze.Presentation.Audio;

namespace GrazePlugin
{
    public static partial class Program
    {
        /// <summary>
        /// renderer listen --audio FILE.wav [--beats-per-bar 4] [--min 60] [--max 200] [--fps 10] [--voices 6] [--lo 28] [--hi 96]:
        /// what a recording sounds like, as data Claude can reason about (the plugin's listen.py turns it into bars, sections, a score
        /// estimate and findings). Beats (MusicBeatDetector), feature frames (level, five bands, brightness, noisiness, loudness and
        /// sharpness after Zwicker, stereo width, onset strength, pitch-class profile), onsets with a drum guess, transcribed notes
        /// (iterative harmonic-sum pitch estimation) and the amplitude envelope. It only reads the audio.
        /// </summary>
        static Dictionary<string, object> Listen(Dictionary<string, string> o)
        {
            if (!o.TryGetValue("audio", out var path)) throw new ArgumentException("--audio FILE.wav is required");
            var audio = WavIO.Read(Path.GetFullPath(path));
            if (audio.Rate < 8000) throw new ArgumentException("the recording's sample rate is below 8 kHz");
            var mono = MusicBeatDetector.Mono(audio.Interleaved, audio.Channels);
            int perBar = (int)D(o, "beats-per-bar", 4);
            double seconds = mono.Length / (double)audio.Rate;
            Dictionary<string, object> beats = null;
            if (seconds >= 3)
            {
                try
                {
                    var a = MusicBeatDetector.Detect(mono, audio.Rate, D(o, "min", 60), D(o, "max", 200), perBar);
                    if (a.BeatSeconds.Length >= 2)
                        beats = new Dictionary<string, object>
                        {
                            ["bpm"] = Math.Round(a.Bpm, 2), ["confidence"] = Math.Round(a.Confidence, 2), ["drift"] = Math.Round(a.Drift, 3),
                            ["downbeatIndex"] = a.DownbeatIndex, ["beatSeconds"] = a.BeatSeconds.Select(x => (object)Math.Round(x, 4)).ToList(),
                        };
                }
                catch (ArgumentException) { }
            }
            var listener = new Listener(audio, mono);
            var onsets = listener.Onsets();
            var notes = listener.Notes((int)D(o, "lo", 28), (int)D(o, "hi", 96), Math.Max(1, Math.Min(10, (int)D(o, "voices", 6))));
            var frames = listener.Frames(Math.Max(1, Math.Min(50, D(o, "fps", 10))));
            return new Dictionary<string, object>
            {
                ["ok"] = true, ["file"] = Path.GetFullPath(path), ["seconds"] = Math.Round(seconds, 3), ["rate"] = audio.Rate, ["channels"] = audio.Channels,
                ["beatsPerBar"] = perBar, ["beats"] = beats,
                ["fps"] = listener.Fps, ["frameFields"] = Listener.FrameFields.ToList<object>(), ["frames"] = frames,
                ["chroma"] = listener.ChromaFrames(), ["onsetFields"] = new List<object> { "seconds", "kind", "strength", "lowRiseDb", "bodyRiseDb", "midRiseDb", "highRiseDb", "flatness", "lowShare", "bodyShare", "midShare", "highShare" },
                ["onsets"] = onsets, ["noteFields"] = new List<object> { "start", "end", "key", "cents", "velocity" }, ["notes"] = notes,
                ["envelope"] = listener.Envelope(),
            };
        }
    }

    /// <summary>The analysis behind <c>renderer listen</c>. Every number is relative to the file (dBFS); loudness assumes 0 dBFS = 100 dB SPL.</summary>
    sealed class Listener
    {
        public static readonly string[] FrameFields =
            { "rmsDb", "peakDb", "low", "lowMid", "mid", "highMid", "high", "centroidHz", "flatness", "loudness", "sharpness", "width", "onset", "tonal" };
        static readonly double[] BandEdges = { 20, 120, 500, 2000, 6000, double.MaxValue };

        readonly WavIO.Audio audio;
        readonly float[] mono;
        readonly int rate;
        public double Fps { get; private set; }

        // Onset pass (10 ms hop): spectral flux, band power and flatness 1-8 kHz.
        double[] flux, noise;
        double[][] bandPower;                               // per onset frame: power 40-150 Hz, 150-600 Hz, 1-5 kHz, above 7 kHz
        double onsetHop;
        // Pitch pass: per pitch frame the pitch classes heard (salience), for the chroma frames.
        double[][] pitchChroma;
        double pitchHop;

        public Listener(WavIO.Audio audio, float[] mono)
        {
            this.audio = audio; this.mono = mono; rate = audio.Rate;
        }

        static int Pow2(double atLeast) { int n = 256; while (n < atLeast) n <<= 1; return n; }
        static double[] Hann(int n) { var w = new double[n]; for (int i = 0; i < n; i++) w[i] = .5 - .5 * Math.Cos(2 * Math.PI * i / n); return w; }
        static double Db(double power) => power > 1e-18 ? 10 * Math.Log10(power) : -180;
        static double R(double v, int digits) => double.IsNaN(v) || double.IsInfinity(v) ? 0 : Math.Round(v, digits);

        /// <summary>Windowed magnitude spectrum of <paramref name="x"/> centred at <paramref name="center"/> (zeros outside), scaled so a
        /// full-scale sine reads about 1 at its bin.</summary>
        static void Spectrum(float[] x, int center, double[] window, double[] re, double[] im, double[] mag)
        {
            int n = window.Length, start = center - n / 2;
            double sum = 0;
            for (int i = 0; i < n; i++)
            {
                int at = start + i;
                re[i] = at >= 0 && at < x.Length ? x[at] * window[i] : 0; im[i] = 0; sum += window[i];
            }
            MusicFft.Transform(re, im);
            double scale = 2 / sum;
            for (int k = 0; k < n / 2; k++) mag[k] = Math.Sqrt(re[k] * re[k] + im[k] * im[k]) * scale;
        }

        // ---------- onsets ----------

        /// <summary>Onsets: [seconds, kind (see <see cref="DrumGuess"/>), strength 0-1, rise in dB of 40-150 Hz, 150-600 Hz, 1-5 kHz and above
        /// 7 kHz, flatness of 1-8 kHz (0 tonal .. 1 noise), share of the onset's energy in each of the four bands].</summary>
        public List<object> Onsets()
        {
            int n = Pow2(rate * .04); onsetHop = rate / 100.0;
            int count = (int)Math.Ceiling(mono.Length / onsetHop) + 1;
            var window = Hann(n); var re = new double[n]; var im = new double[n]; var mag = new double[n / 2]; var prev = new double[n / 2];
            flux = new double[count]; noise = new double[count];
            bandPower = new double[count][];
            double binHz = rate / (double)n;
            for (int t = 0; t < count; t++)
            {
                Spectrum(mono, (int)(t * onsetHop), window, re, im, mag);
                double logSum = 0, linSum = 0; int noisy = 0;
                var power = bandPower[t] = new double[4];
                for (int k = 1; k < n / 2; k++)
                {
                    double hz = k * binHz, v = Math.Log(1 + 1000 * mag[k]), rise = Math.Max(0, v - prev[k]); prev[k] = v;
                    if (hz < 30) continue;
                    double e = mag[k] * mag[k];
                    if (hz >= 40 && hz < 150) power[0] += e; else if (hz >= 150 && hz < 600) power[1] += e;
                    else if (hz >= 1000 && hz < 5000) power[2] += e; else if (hz >= 7000) power[3] += e;
                    flux[t] += rise;
                    if (hz >= 1000 && hz < 8000) { double p = mag[k] * mag[k] + 1e-20; logSum += Math.Log(p); linSum += p; noisy++; }
                }
                noise[t] = noisy > 0 ? Math.Exp(logSum / noisy) / (linSum / noisy) : 0;
            }
            flux[0] = 0;    // the first frame rises from silence by definition
            double max = flux.Max();
            var onsets = new List<object>();
            if (max <= 0) return onsets;
            int last = -1000;
            for (int t = 1; t < count - 1; t++)
            {
                double v = flux[t];
                if (v < .04 * max || t - last < 5) continue;
                bool peak = true;
                for (int j = Math.Max(0, t - 3); j <= Math.Min(count - 1, t + 3) && peak; j++) if (flux[j] > v) peak = false;
                if (!peak) continue;
                double mean = 0; int m = 0;
                for (int j = Math.Max(0, t - 50); j <= Math.Min(count - 1, t + 50); j++) { mean += flux[j]; m++; }
                if (v < 1.4 * mean / m) continue;
                last = t;
                var rise = new double[4]; var after = new double[4];
                for (int b = 0; b < 4; b++)
                {
                    double before = 0; int m2 = 0;
                    for (int j = t; j <= Math.Min(count - 1, t + 2); j++) after[b] = Math.Max(after[b], bandPower[j][b]);
                    for (int j = Math.Max(0, t - 5); j <= t - 2; j++) { before += bandPower[j][b]; m2++; }
                    before = m2 > 0 ? before / m2 : 0;
                    rise[b] = after[b] > 1e-14 ? 10 * Math.Log10((after[b] + 1e-14) / (before + 1e-14)) : 0;
                }
                double all = after.Sum() + 1e-14;
                var share = after.Select(x => x / all).ToArray();
                double flat = Math.Max(noise[t], t + 1 < count ? noise[t + 1] : 0);
                onsets.Add(new List<object> { R(t * onsetHop / rate, 3), DrumGuess(rise, share, flat), R(v / max, 3), R(rise[0], 1), R(rise[1], 1), R(rise[2], 1), R(rise[3], 1), R(flat, 3),
                    R(share[0], 3), R(share[1], 3), R(share[2], 3), R(share[3], 3) });
            }
            return onsets;
        }

        /// <summary>
        /// What struck, from how much each band jumped (dB), how much of the onset's energy each band holds and how noisy 1-8 kHz is:
        /// "kick" (40-600 Hz jump), "snare" (noisy with a body or mid jump), "hat" (a jump above 7 kHz), joined with "+" when they hit
        /// together; "tonal" for a note onset with none of them. The shares keep a band that jumped from silence but holds almost nothing
        /// (an isolated stem) from counting. Fitted on the built-in drum kit in three songs (F1 0.75-0.96 in full mixes, 0.99-1.0 as
        /// stems): a kick under a held bass and a snare under a bright lead are missed most; acoustic kits read less reliably.
        /// </summary>
        static string DrumGuess(double[] rise, double[] share, double flatness)
        {
            var kinds = new List<string>();
            if (rise[0] + rise[1] >= 3.5 && rise[0] >= .5 && share[0] + share[1] >= .3 && share[0] >= .15) kinds.Add("kick");
            bool snare = flatness >= .38 && Math.Max(rise[1], rise[2]) >= 2.5;
            if (snare) kinds.Add("snare");
            bool hat = (rise[3] >= 9 && share[3] >= .005) || (rise[3] >= 3 && rise[3] >= Math.Max(rise[0], Math.Max(rise[1], rise[2])) + 2);
            if (hat && (!snare || rise[3] >= 20)) kinds.Add("hat");
            return kinds.Count == 0 ? "tonal" : string.Join("+", kinds);
        }

        static double Percentile(double[] values, double q)
        {
            var sorted = values.Where(v => v > 0).OrderBy(v => v).ToArray();
            return sorted.Length == 0 ? 0 : sorted[Math.Min(sorted.Length - 1, (int)(q * sorted.Length))];
        }

        // ---------- feature frames ----------

        /// <summary>One row per 1/fps seconds (see <see cref="FrameFields"/>). Call after <see cref="Onsets"/> and <see cref="Notes"/> (the onset and tonal columns).</summary>
        public List<object> Frames(double fps)
        {
            Fps = fps;
            double hop = rate / fps;
            int count = (int)Math.Ceiling(mono.Length / hop), n = Pow2(rate * .085);
            var window = Hann(n); var re = new double[n]; var im = new double[n]; var mag = new double[n / 2];
            double binHz = rate / (double)n, wsum = window.Sum(w => w * w), norm = 2 / (n * wsum), wlin = window.Sum();
            // A-weighting per bin (as power) and the Bark band of each bin (Zwicker loudness with 24 critical bands).
            var aWeight = new double[n / 2]; var bark = new int[n / 2];
            for (int k = 0; k < n / 2; k++)
            {
                double f = Math.Max(1, k * binHz), f2 = f * f;
                double ra = 12194.0 * 12194 * f2 * f2 / ((f2 + 20.6 * 20.6) * Math.Sqrt((f2 + 107.7 * 107.7) * (f2 + 737.9 * 737.9)) * (f2 + 12194.0 * 12194));
                aWeight[k] = Math.Pow(10, (20 * Math.Log10(ra) + 2.0) / 10);
                double z = 13 * Math.Atan(.00076 * f) + 3.5 * Math.Atan(f / 7500 * (f / 7500));
                bark[k] = k == 0 || f < 20 ? -1 : Math.Min(23, (int)z);
            }
            var rows = new List<object>(count);
            var bands = new double[5]; var barkE = new double[24];
            for (int t = 0; t < count; t++)
            {
                int a = (int)(t * hop), b = Math.Min(mono.Length, (int)((t + 1) * hop));
                double sq = 0, peak = 0, mid = 0, side = 0;
                for (int i = a; i < b; i++) { double v = mono[i]; sq += v * v; peak = Math.Max(peak, Math.Abs(v)); }
                if (audio.Channels >= 2)
                    for (int i = a; i < b; i++)
                    {
                        double l = audio.Interleaved[i * audio.Channels], r = audio.Interleaved[i * audio.Channels + 1];
                        mid += (l + r) * (l + r) * .25; side += (l - r) * (l - r) * .25;
                    }
                // the spectrum at the middle of the frame, from the windowed FFT (power per bin like Analysis.cs)
                int center = (a + b) / 2, start = center - n / 2;
                for (int i = 0; i < n; i++) { int at = start + i; re[i] = at >= 0 && at < mono.Length ? mono[at] * window[i] : 0; im[i] = 0; }
                MusicFft.Transform(re, im);
                Array.Clear(bands, 0, 5); Array.Clear(barkE, 0, 24);
                double total = 0, weighted = 0, logSum = 0, linSum = 0; int flatBins = 0;
                for (int k = 1; k < n / 2; k++)
                {
                    double p = (re[k] * re[k] + im[k] * im[k]) * norm, hz = k * binHz;
                    for (int band = 0; band < 5; band++) if (hz >= BandEdges[band] && hz < BandEdges[band + 1]) { bands[band] += p; break; }
                    if (hz >= 20 && hz <= 16000) { total += p; weighted += p * hz; }
                    if (hz >= 100 && hz <= 10000) { logSum += Math.Log(p + 1e-20); linSum += p + 1e-20; flatBins++; }
                    if (bark[k] >= 0) barkE[bark[k]] += p * aWeight[k];
                }
                // Zwicker: specific loudness per critical band, E in sound intensity relative to the hearing threshold (0 dBFS = 100 dB SPL)
                double loud = 0, sharpNum = 0;
                for (int z = 0; z < 24; z++)
                {
                    double e = barkE[z] * 1e10, eTq = 2.5;
                    double nz = e > 0 ? Math.Max(0, .08 * Math.Pow(eTq, .23) * (Math.Pow(.5 + .5 * e / eTq, .23) - 1)) : 0;
                    loud += nz;
                    double zc = z + .5;
                    sharpNum += nz * zc * (zc < 15.8 ? 1 : .066 * Math.Exp(.171 * zc));
                }
                int fa = (int)(a / onsetHop), fb = Math.Max(fa + 1, (int)(b / onsetHop));
                double onset = 0; for (int f = fa; f < fb && f < flux.Length; f++) onset += flux[f];
                int pa = (int)(a / (pitchHop > 0 ? pitchHop : 1)), pb = Math.Max(pa + 1, (int)(b / (pitchHop > 0 ? pitchHop : 1)));
                double tonal = 0;
                if (pitchChroma != null) for (int f = pa; f < pb && f < pitchChroma.Length; f++) tonal += pitchChroma[f].Sum();
                int len = Math.Max(1, b - a);
                rows.Add(new List<object>
                {
                    R(Db(sq / len), 1), R(Db(peak * peak), 1),
                    R(Db(bands[0]), 1), R(Db(bands[1]), 1), R(Db(bands[2]), 1), R(Db(bands[3]), 1), R(Db(bands[4]), 1),
                    R(total > 0 ? weighted / total : 0, 0), R(flatBins > 0 && linSum > 0 ? Math.Exp(logSum / flatBins) / (linSum / flatBins) : 0, 3),
                    R(loud, 2), R(loud > 1e-6 ? .11 * sharpNum / loud : 0, 2), R(mid > 1e-12 ? Math.Sqrt(side / mid) : 0, 2),
                    R(onset / (fb - fa), 2), R(tonal / Math.Max(1, pb - pa), 3),
                });
            }
            return rows;
        }

        /// <summary>Pitch-class profile per feature frame (12 values, the strongest = 1, from the transcription's pitch salience).</summary>
        public List<object> ChromaFrames()
        {
            var rows = new List<object>();
            if (pitchChroma == null || Fps <= 0) return rows;
            double hop = rate / Fps;
            int count = (int)Math.Ceiling(mono.Length / hop);
            for (int t = 0; t < count; t++)
            {
                int pa = (int)(t * hop / pitchHop), pb = Math.Max(pa + 1, (int)((t + 1) * hop / pitchHop));
                var c = new double[12];
                for (int f = pa; f < pb && f < pitchChroma.Length; f++) for (int i = 0; i < 12; i++) c[i] += pitchChroma[f][i];
                double max = c.Max();
                rows.Add(c.Select(v => (object)(max > 0 ? R(v / max, 2) : 0)).ToList());
            }
            return rows;
        }

        // ---------- transcription ----------

        struct Peak { public double Hz, Amp; }

        /// <summary>
        /// Notes [start, end, key, cents, velocity 0-1]: per 20 ms frame, spectral peaks (a long window below 300 Hz for the bass, a short
        /// one above), then pitches picked one at a time by harmonic sum (the fundamental must be there) with the chosen pitch's partials
        /// taken out (Klapuri's iterative estimation, simplified); frames of one pitch join into notes, split where the level dips (a
        /// repeated note) and snapped to a nearby onset.
        /// </summary>
        public List<object> Notes(int lo, int hi, int voices)
        {
            int d = Math.Max(1, (int)Math.Round(rate / 11025.0));
            double sr = rate / (double)d;
            var x = Decimate(mono, d);
            pitchHop = .02 * rate;                         // in samples of the original rate
            double hop = .02 * sr;
            int nl = Pow2(sr * .3), ns = nl / 2;
            var wl = Hann(nl); var ws = Hann(ns);
            var rel = new double[nl]; var iml = new double[nl]; var magL = new double[nl / 2];
            var res = new double[ns]; var ims = new double[ns]; var magS = new double[ns / 2];
            int count = (int)Math.Ceiling(x.Length / hop) + 1;
            pitchChroma = new double[count][];
            var heard = new List<(int key, double s, double cents)>[count];
            double split = 300, nyquist = sr / 2 * .95;
            var peaks = new List<Peak>();
            for (int t = 0; t < count; t++)
            {
                int c = (int)(t * hop);
                Spectrum(x, c, wl, rel, iml, magL);
                Spectrum(x, c, ws, res, ims, magS);
                peaks.Clear();
                double frameMax = 0;
                for (int k = 1; k < nl / 2; k++) if (k * sr / nl < split) frameMax = Math.Max(frameMax, magL[k]);
                for (int k = 1; k < ns / 2; k++) if (k * sr / ns >= split) frameMax = Math.Max(frameMax, magS[k]);
                pitchChroma[t] = new double[12];
                heard[t] = new List<(int, double, double)>();
                if (frameMax < 1e-5) continue;                 // below -100 dBFS: silence
                FindPeaks(magL, sr / nl, 25, split, frameMax, peaks);
                FindPeaks(magS, sr / ns, split, nyquist, frameMax, peaks);
                if (peaks.Count == 0) continue;
                var amps = peaks.Select(p => p.Amp).ToArray();
                double first = 0;
                for (int v = 0; v < voices; v++)
                {
                    int bestKey = -1; double best = 0; int[] bestMatch = null;
                    foreach (var p in peaks)
                    {
                        if (p.Hz <= 0) continue;
                        int key = (int)Math.Round(69 + 12 * Math.Log(p.Hz / 440, 2));
                        if (key < lo || key > hi) continue;
                        if (heard[t].Any(h => h.key == key)) continue;
                        var match = Harmonics(key, peaks, amps, nyquist, out double s);
                        if (match == null) continue;
                        // what is left of a chosen note's overtones (octave, twelfth, two octaves) or of its neighbour (a glide or
                        // vibrato) needs much more evidence to count as a note of its own
                        foreach (var h in heard[t])
                        {
                            int up = key - h.key;
                            if (up == 12 || up == 19 || up == 24) s *= .4;
                            else if (up == 1 || up == -1) s *= .3;
                        }
                        if (s > best) { best = s; bestKey = key; bestMatch = match; }
                    }
                    if (bestKey < 0 || (v > 0 && best < .2 * first)) break;
                    if (v == 0) first = best;
                    // refine the pitch from the matched partials, then take this pitch's share out of them
                    double sum = 0, wsum = 0;
                    for (int h = 0; h < bestMatch.Length; h++)
                    {
                        int j = bestMatch[h]; if (j < 0) continue;
                        double w = amps[j];
                        sum += w * (69 + 12 * Math.Log(peaks[j].Hz / (h + 1) / 440, 2)); wsum += w;
                    }
                    double cents = wsum > 0 ? (sum / wsum - bestKey) * 100 : 0;
                    for (int h = 0; h < bestMatch.Length; h++)
                    {
                        int j = bestMatch[h]; if (j < 0) continue;
                        if (h == 0) { amps[j] = 0; continue; }
                        double before = bestMatch[h - 1] >= 0 ? peaks[bestMatch[h - 1]].Amp : 0;
                        double after = h + 1 < bestMatch.Length && bestMatch[h + 1] >= 0 ? peaks[bestMatch[h + 1]].Amp : before;
                        double expected = Math.Max(before, after) > 0 ? (before + after) / 2 : amps[j];
                        amps[j] = Math.Max(0, amps[j] - Math.Min(amps[j], expected));
                    }
                    heard[t].Add((bestKey, best, cents));
                    pitchChroma[t][((bestKey % 12) + 12) % 12] += best;
                }
            }
            return Track(heard, hop / sr, nl / sr, ns / sr, split);
        }

        static void FindPeaks(double[] mag, double binHz, double fromHz, double toHz, double frameMax, List<Peak> peaks)
        {
            int n = mag.Length;
            var prefix = new double[n + 1];
            for (int k = 0; k < n; k++) prefix[k + 1] = prefix[k] + mag[k];
            int a = Math.Max(2, (int)Math.Ceiling(fromHz / binHz)), b = Math.Min(n - 2, (int)(toHz / binHz));
            double floor = frameMax * .001;                    // 60 dB below the frame's strongest peak
            for (int k = a; k <= b; k++)
            {
                double v = mag[k];
                if (v < floor || v <= mag[k - 1] || v < mag[k + 1]) continue;
                int l = Math.Max(1, (int)(k / 1.26)), r = Math.Min(n - 1, (int)(k * 1.26) + 1);   // a third of an octave around it
                double local = (prefix[r + 1] - prefix[l]) / (r - l + 1);
                if (v < 2.5 * local) continue;
                double al = Math.Log(mag[k - 1] + 1e-12), bl = Math.Log(v + 1e-12), cl = Math.Log(mag[k + 1] + 1e-12);
                double den = al - 2 * bl + cl, off = Math.Abs(den) > 1e-12 ? .5 * (al - cl) / den : 0;
                off = Math.Max(-.5, Math.Min(.5, off));
                peaks.Add(new Peak { Hz = (k + off) * binHz, Amp = Math.Exp(bl - .25 * (al - cl) * off) });
            }
        }

        /// <summary>The strongest peak (current amplitude) within half a semitone of each partial of <paramref name="key"/>; null when the
        /// fundamental is missing or too weak to be this pitch.</summary>
        static int[] Harmonics(int key, List<Peak> peaks, double[] amps, double nyquist, out double salience)
        {
            double f0 = 440 * Math.Pow(2, (key - 69) / 12.0);
            int count = Math.Max(1, Math.Min(10, (int)(nyquist / f0)));
            var match = new int[count];
            salience = 0; double strongest = 0; int found = 0;
            for (int h = 0; h < count; h++)
            {
                double target = f0 * (h + 1), lo = target * .9715, hi = target * 1.0293;
                int best = -1;
                for (int j = 0; j < peaks.Count; j++)
                    if (peaks[j].Hz >= lo && peaks[j].Hz <= hi && amps[j] > 0 && (best < 0 || amps[j] > amps[best])) best = j;
                match[h] = best;
                if (best < 0) continue;
                found++;
                strongest = Math.Max(strongest, amps[best]);
                salience += Math.Pow(.8, h) * amps[best];
            }
            // a lone partial above C3 is a note only when it dominates the frame (a sine, a whistle); otherwise it is someone's overtone
            if (match[0] < 0 || amps[match[0]] < .08 * strongest || (found < 2 && key >= 48 && amps[match[0]] < .5 * amps.Max())) return null;
            return match;
        }

        List<object> Track(List<(int key, double s, double cents)>[] heard, double frame, double longWindow, double shortWindow, double split)
        {
            var segments = new List<(int key, int a, int b, double s, double cents)>();
            var byKey = new Dictionary<int, List<(int t, double s, double cents)>>();
            for (int t = 0; t < heard.Length; t++)
                foreach (var h in heard[t])
                {
                    if (!byKey.TryGetValue(h.key, out var list)) byKey[h.key] = list = new List<(int, double, double)>();
                    list.Add((t, h.s, h.cents));
                }
            foreach (var pair in byKey)
            {
                var list = pair.Value;
                int i = 0;
                while (i < list.Count)
                {
                    int j = i;
                    while (j + 1 < list.Count && list[j + 1].t - list[j].t <= 3) j++;   // gaps of up to two frames belong to the note
                    // salience over the run, with gap frames at zero, then split at dips (a repeated note)
                    int a = list[i].t, b = list[j].t;
                    var s = new double[b - a + 1]; var cents = new double[b - a + 1];
                    for (int k = i; k <= j; k++) { s[list[k].t - a] = list[k].s; cents[list[k].t - a] = list[k].cents; }
                    int from = 0;
                    for (int k = 2; k < s.Length - 2; k++)
                    {
                        if (!(s[k] <= s[k - 1] && s[k] <= s[k + 1])) continue;
                        double before = 0, after = 0;
                        for (int m = Math.Max(from, k - 8); m < k; m++) before = Math.Max(before, s[m]);
                        for (int m = k + 1; m <= Math.Min(s.Length - 1, k + 8); m++) after = Math.Max(after, s[m]);
                        if (s[k] < .55 * Math.Min(before, after) && k - from >= 3)
                        {
                            Add(segments, pair.Key, a + from, a + k, s, cents, from, k);
                            from = k + 1;
                        }
                    }
                    Add(segments, pair.Key, a + from, b, s, cents, from, s.Length - 1);
                    i = j + 1;
                }
            }
            var notes = new List<object>();
            if (segments.Count == 0) return notes;
            var strengths = segments.Select(g => g.s).OrderBy(v => v).ToArray();
            double reference = strengths[Math.Min(strengths.Length - 1, (int)(.95 * strengths.Length))];
            var onsetTimes = new List<double>();
            for (int t = 1; t + 1 < flux.Length; t++) if (flux[t] > 0 && flux[t] >= flux[t - 1] && flux[t] > flux[t + 1]) onsetTimes.Add(t * onsetHop / rate);
            onsetTimes.Sort();
            foreach (var g in segments.OrderBy(g => g.a).ThenBy(g => g.key))
            {
                if (g.s < .04 * reference) continue;
                double hz = 440 * Math.Pow(2, (g.key - 69) / 12.0);
                // frame times are window centres: a note is first heard when about a third of the window covers it, and the long (bass)
                // window keeps hearing it after it stops (offsets measured on rendered songs)
                bool low = hz < split;
                double window = low ? longWindow : shortWindow;
                double start = g.a * frame - .21 * window, end = (g.b + 1) * frame - (low ? 0 : .58) * window;
                double snap = Nearest(onsetTimes, start);
                if (!double.IsNaN(snap) && Math.Abs(snap - start) < .07) start = snap;
                if (end - start < .05) continue;
                double velocity = Math.Max(.05, Math.Min(1, .2 + .8 * Math.Sqrt(g.s / reference)));
                notes.Add(new List<object> { R(start, 3), R(end, 3), g.key, R(g.cents, 0), R(velocity, 2) });
            }
            return notes;
        }

        static void Add(List<(int key, int a, int b, double s, double cents)> segments, int key, int a, int b, double[] s, double[] cents, int from, int to)
        {
            if (b - a + 1 < 3) return;
            double sum = 0, c = 0, w = 0;
            for (int k = from; k <= to; k++) { sum += s[k]; if (s[k] > 0) { c += cents[k] * s[k]; w += s[k]; } }
            segments.Add((key, a, b, sum / (to - from + 1), w > 0 ? c / w : 0));
        }

        static double Nearest(List<double> sorted, double t)
        {
            if (sorted.Count == 0) return double.NaN;
            int i = sorted.BinarySearch(t); if (i < 0) i = ~i;
            double best = double.NaN;
            if (i < sorted.Count) best = sorted[i];
            if (i > 0 && (double.IsNaN(best) || t - sorted[i - 1] < best - t)) best = sorted[i - 1];
            return best;
        }

        /// <summary>Low-pass (windowed sinc, Blackman) and keep every d-th sample.</summary>
        static float[] Decimate(float[] x, int d)
        {
            if (d <= 1) return x;
            const int half = 32;
            var h = new double[2 * half + 1];
            double fc = .45 / d, sum = 0;
            for (int i = -half; i <= half; i++)
            {
                double sinc = i == 0 ? 2 * fc : Math.Sin(2 * Math.PI * fc * i) / (Math.PI * i);
                double w = .42 + .5 * Math.Cos(Math.PI * i / half) + .08 * Math.Cos(2 * Math.PI * i / half);
                h[i + half] = sinc * w; sum += h[i + half];
            }
            for (int i = 0; i < h.Length; i++) h[i] /= sum;
            var y = new float[x.Length / d];
            for (int m = 0; m < y.Length; m++)
            {
                double acc = 0; int c = m * d;
                for (int i = -half; i <= half; i++) { int at = c + i; if (at >= 0 && at < x.Length) acc += h[i + half] * x[at]; }
                y[m] = (float)acc;
            }
            return y;
        }

        // ---------- envelope ----------

        /// <summary>Shape of the whole sound (for effects and one-shots): when it starts and peaks, how fast it attacks, how long it rings.</summary>
        public Dictionary<string, object> Envelope()
        {
            int step = Math.Max(1, rate / 500), win = Math.Max(step, rate / 200);       // 2 ms steps, 5 ms RMS
            int count = mono.Length / step;
            var env = new double[Math.Max(1, count)];
            double peak = 0, sq = 0; int peakAt = 0;
            for (int i = 0; i < mono.Length; i++) sq += mono[i] * (double)mono[i];
            for (int t = 0; t < count; t++)
            {
                double s = 0; int a = t * step, b = Math.Min(mono.Length, a + win);
                for (int i = a; i < b; i++) s += mono[i] * (double)mono[i];
                env[t] = Math.Sqrt(s / Math.Max(1, b - a));
                if (env[t] > peak) { peak = env[t]; peakAt = t; }
            }
            var result = new Dictionary<string, object> { ["peakDb"] = R(Db(peak * peak), 1), ["rmsDb"] = R(Db(sq / Math.Max(1, mono.Length)), 1) };
            if (peak < 1e-5) { result["silent"] = true; return result; }
            double dt = step / (double)rate;
            int First(double ratio) { for (int t = 0; t < count; t++) if (env[t] >= peak * ratio) return t; return 0; }
            int Last(double ratio) { for (int t = count - 1; t >= 0; t--) if (env[t] >= peak * ratio) return t; return count - 1; }
            int start = First(.01), t10 = First(.1), t90 = First(.9), end = Last(.01);
            int fall20 = peakAt; while (fall20 < count - 1 && env[fall20] >= peak * .1) fall20++;
            result["startSeconds"] = R(start * dt, 3);
            result["peakSeconds"] = R(peakAt * dt, 3);
            result["attackMs"] = R((t90 - t10) * dt * 1000, 1);
            result["decay20Seconds"] = R((fall20 - peakAt) * dt, 3);       // peak to 20 dB down
            result["tailSeconds"] = R((end - peakAt) * dt, 3);              // peak to 40 dB down for good
            result["soundingSeconds"] = R((end - start) * dt, 3);
            result["crestDb"] = R(Db(peak * peak) - Db(sq / Math.Max(1, mono.Length)), 1);
            return result;
        }
    }
}
