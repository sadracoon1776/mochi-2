# MOCHI's handmade voice — Voice Identity 1.0

## What is implemented

MOCHI's speech output uses an original formant synthesizer rather than a
Windows/browser voice, neural voice model, voice recording, or speech API.
The same player serves the primary Mochi-2 Interface.html and classic fallback.

- **Voice preview**: hear the built-in introduction, even if automatic reading
  and microphone recognition are off.
- **Read aloud**: opt in to spoken replies; the switch is remembered locally.
- **Voice settings**: persist pitch (100–360 Hz), speed (0.75–1.30×), and
  twelve independent acoustic controls; the default fundamental frequency is
  175 Hz. **Reset voice identity** restores the tuned profile, while old
  explicitly saved pitch/speed preferences remain valid until changed/reset.
- **Stop speaking**: cancel playback and any outstanding audio fetch; new chat
  turns, microphone activation, clear, and page navigation stop old speech.
- **Talk**: still uses local microphone capture and Vosk. Online, explicitly
  type `set up voice` once to install the optional recognizer and download
  its English model (~40 MB compressed, ~68 MB unpacked in the tested copy).
  With it installed, recognition works offline. The voice output does not
  use or require Vosk at all.

## Voice Identity 1.0 — warm, mature feminine target

This is one voice architecture, not different voicebanks for different moods.
The requested semi-deep anime-inspired tone is an engineering target; it has
not been established through human listener evaluation. Voicebank GEN,
tension or singing vibrato scales aren't used in this handmade speech engine.

| Control | Default | Effect |
|---|---:|---|
| Pitch | 175 Hz | Glottal oscillator fundamental |
| Formant scale (voice_depth) | 0.90× | Lowers the vocal tract resonances relative to the neutral colour; F1, F2, F3/F4 shift by different factors |
| Feminine resonance | 0.65 | Adjusts upper and lower tract resonance proportions independently of F0 |
| Breathiness | 0.12 | Independent aspiration noise in voiced speech |
| Vocal weight | 0.65 | Glottal pulse width/harmonic energy and ~+1.95 dB at 275 Hz |
| Pitch expression | 0.42 | Restrained phrase pitch contours with a 22 ms smoothing time constant |
| Articulation speed (rate) | 1.00× | Timing of the same phonetic sequence |
| Emotional intensity | 0.35 | Stress energy, stressed-vowel timing and phrase pauses, not a different voice |
| Subtle glottal fry | 0.08 | Irregular glottal onsets only in low-register phrases; no regular singing vibrato |
| Brightness | 0.55 | A gentle -2.25 dB high shelf centered at 8.4 kHz |
| Upper-formant presence | 0.00 | Optional parallel reinforcement of F2–F4 from a differentiated glottal source; zero preserves the original base waveform |
| Syllable lilt | 0.00 | Optional within-vowel pitch arches, wider phrase contours, and anticipatory coda glides; zero preserves the original prosody |
| Cycle jitter | 0% | Bounded deterministic cycle-to-cycle period perturbation, independent of global pitch |
| Cycle shimmer | 0% | Bounded deterministic cycle-to-cycle amplitude perturbation |

The ordinary ARPAbet vowels retain their distinct acoustic targets. Front
vowels receive less F2 scaling than back vowels to preserve their contrast.
Vocal weight, pitch and resonance controls do not resample the output or
change its playback speed. Peak normalization and measured
frequency-selective EQ provide warmth without flattening the speech.

The UI spec is emitted by the loopback host from the same validated control
definitions used by synthesis. Owner settings persist locally in the browser;
each utterance snapshots them so moving sliders mid-reply cannot change its
voice halfway through. There is no emotional inference or automatic voice
switching. The reset button puts all settings back on the base profile. Upper-formant presence remains zero in the base profile, so auditioning a brighter reference does not change the default voice.

**Load voice profile** accepts a small local JSON file in the portable
`mochi-voice-profile/2` format; older `mochi-voice-profile/1` settings-only
presets migrate with syllable lilt, jitter and shimmer zero and the original oscillator. **Save
voice profile** exports the current settings in the current format. Files
contain only the complete set of fourteen numeric controls and optionally a
128-point, bounded, normalized periodic excitation template; no recorded
words, phrases, song data, source pitch timeline, code, model weights, or
links.
Import validates every field, range, and slider step before applying anything;
invalid or stale selections leave settings unchanged. The source badge indicates whether a reference pulse is active. **Use original oscillator** clears the optional pulse without resetting sliders. A profile import is
a local browser operation, not a document upload or chat memory operation.
This makes it practical to audition acoustic settings derived from a private
vocal reference without storing the reference itself in a repository.

## Signal path

English text → punctuation/number normalization → pronunciation lookup →
ARPAbet phonemes with stress → glottal oscillator → moving vocal-tract
resonances, fricative noise and consonant closures/releases → phrase pitch,
timing and intonation → bounded 22,050 Hz mono signed 16-bit PCM WAV →
local browser playback.

The filters, oscillator, fallback grapheme rules, durations, pitch contours,
noise and playback code are made in MOCHI. The licensed CMU Pronouncing
Dictionary is included as text data (126,052 indexed first pronunciations,
~753 KB compressed, not a speech model); its exact source and license are
in `mochi_model/pronunciation/`. Integrity checks bound compressed and
expanded sizes, and validate the source SHA-256 before lookup. It loads
lazily and shares repeated phoneme strings. The whole speech output path
uses only Python standard-library modules and the browser's audio player.
The optional reference pulse changes the actual glottal oscillator rather than
merely its EQ. At unit phase the oscillator interpolates the 128-point
template at the requested speaking pitch; the formant tract and original
text-to-phoneme pipeline remain in charge of the words. There is no playback
or resampling of a recorded phrase. Reference calibration applies LPC
inverse filtering, aligns voiced closures, robustly aggregates and normalizes
their periods, then stores just that one periodic shape. The original
oscillator remains available and the default waveform is unchanged.

No new system voices, microphone recordings, external audio services, or
speech files are installed by playback. The loopback-only `POST /speak`
accepts text, optional pitch, rate, a bounded acoustic profile and one optional bounded excitation pulse, rejects foreign origins, requires
JSON, returns no-store WAV, and bounds each request to 400 characters and
45 seconds. The browser chunks long replies and never calls browser speech
synthesis. It cancels pending playback locally, though an already-started
bounded synthesis request may finish on the host. Speech does not alter
owner memory or invoke any model.

Render the original voice directly to a file, even with Python site packages
disabled:

```sh
python -S -m mochi_model.formant mochi.wav
python -S -m mochi_model.formant mochi.wav --text "Hello, I am Mochi." --pitch 175 --rate 0.95 --voice-depth 0.92 --vocal-weight 0.7
python -S -m mochi_model.formant mochi.wav --profile-file private-voice.json
```

## Private reference calibration

For a local vocal-only PCM WAV of 1–60 seconds, optionally install the
analysis libraries `numpy`, `scipy` and `praat-parselmouth` on the machine
where the owner has the reference. These are not runtime dependencies;
calibration does not download anything or call any service. Up to four
short mono/stereo clips can be used.

```sh
python tools/calibrate_voice_pulse.py clip1.wav clip2.wav --out private-voice.json --pitch 205 --syllable-lilt 0.56
python -S -m mochi_model.formant sample.wav --profile-file private-voice.json
python tools/voice_probe.py PATH_TO_EXISTING_VOICE_DATA --profile-file private-voice.json
```

The tool is designed to derive an average source waveform, not clone a
speaker or infer their normal spoken pitch from singing. The owner sets
speaking pitch and other controls independently. It requires sufficiently
stable voiced frames; high-pitched or noisy recordings may introduce
estimation error. Keep reference recordings and personal profiles private.
A calibrated voice must still be auditioned for clarity and character.

## Acceptance and limitations

The waveform is reproducible, non-silent, peak-bounded and has a standard WAV
header. Tests compare each control's actual rendered waveform, confirm
with autocorrelation that changing the formant scale does not change F0,
and measure the EQ response. The browser smoke tests actually start audio
playback, verify the posted profile and saved controls, reset, cancel playback,
and exercise both the canonical and classic UI.
The real launcher can generate audio in strict offline mode without a voice
or recognition model installed.

This is a deliberately synthetic **first voice identity**, not a production-quality
human voice. The English lexicon provides ordinary word pronunciations,
not a context-aware grapheme model; homographs use their first pronunciation
and unknown words are approximated. Prosody is rule-based. In a small local
diagnostic, the existing human-speech Vosk recognizer misrecognized many of
the generated words in the preceding engine: 34 edit errors over 42 reference words (81.0% WER).
The chosen warm 175 Hz / 0.90× profile reduced errors to 29/42 (69.0%)
on those same five phrases, and from 17/23 to 16/23 on three additional
phrases. These sets informed the tuning, so they are not a generalization test.
Three independent phrases were tested after selecting the profile: errors were
20/24 for the previous engine and 21/24 for this engine. Thus clarity is
still uneven; the improvement in the tuning set does not prove better speech
in general.
This is not a human listening assessment, but is concrete evidence that
articulation needs further tuning. The engine should not be described as
humanlike or fully intelligible yet. Repeat the diagnostic without any
download using the existing recognizer:

```sh
python tools/voice_probe.py PATH_TO_EXISTING_VOICE_DATA --set all
python tools/voice_probe.py PATH_TO_EXISTING_VOICE_DATA --voice-depth 0.94 --pitch 180
```

Future voice work should focus on phoneme transitions, voiced/unvoiced
consonant energy and sentence stress, and compare independent listening
samples before claiming improvement.
