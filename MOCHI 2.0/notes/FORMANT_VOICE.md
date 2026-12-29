# MOCHI's handmade voice (first version)

## What is implemented

MOCHI's speech output uses an original formant synthesizer rather than a
Windows/browser voice, neural voice model, voice recording, or speech API.
The same player serves the primary Mochi-2 Interface.html and classic fallback.

- **Voice preview**: hear the built-in introduction, even if automatic reading
  and microphone recognition are off.
- **Read aloud**: opt in to spoken replies; the switch is remembered locally.
- **Voice settings**: persist pitch (100–240 Hz) and speed (0.75–1.30×);
  the default fundamental frequency is 145 Hz.
- **Stop speaking**: cancel playback and any outstanding audio fetch; new chat
  turns, microphone activation, clear, and page navigation stop old speech.
- **Talk**: still uses local microphone capture and Vosk. Online, explicitly
  type `set up voice` once to install the optional recognizer and download
  its English model (~40 MB compressed, ~68 MB unpacked in the tested copy).
  With it installed, recognition works offline. The voice output does not
  use or require Vosk at all.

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

No new system voices, microphone recordings, external audio services, or
speech files are installed by playback. The loopback-only `POST /speak`
accepts text, optional pitch and rate, rejects foreign origins, requires
JSON, returns no-store WAV, and bounds each request to 400 characters and
45 seconds. The browser chunks long replies and never calls browser speech
synthesis. It cancels pending playback locally, though an already-started
bounded synthesis request may finish on the host. Speech does not alter
owner memory or invoke any model.

Render the original voice directly to a file, even with Python site packages
disabled:

```sh
python -S -m mochi_model.formant mochi.wav
python -S -m mochi_model.formant mochi.wav --text "Hello, I am Mochi." --pitch 145 --rate 0.9
```

## Acceptance and limitations

The waveform is reproducible, non-silent, peak-bounded and has a standard WAV
header. The browser smoke tests actually start audio playback, verify pitch
and speed, cancel playback, and exercise both the canonical and classic UI.
The real launcher can generate audio in strict offline mode without a voice
or recognition model installed.

This is a deliberately synthetic **first voice**, not a production-quality
human voice. The English lexicon provides ordinary word pronunciations,
not a context-aware grapheme model; homographs use their first pronunciation
and unknown words are approximated. Prosody is rule-based. In a small local
diagnostic, the existing human-speech Vosk recognizer misrecognized many of
the generated words: 34 edit errors over 42 reference words (81.0% WER).
This is not a human listening assessment, but is concrete evidence that
articulation needs further tuning. The engine should not be described as
humanlike or fully intelligible yet. Repeat the diagnostic without any
download using the existing recognizer:

```sh
python tools/voice_probe.py PATH_TO_EXISTING_VOICE_DATA
```

Future voice work should focus on phoneme transitions, voiced/unvoiced
consonant energy and sentence stress, and compare independent listening
samples before claiming improvement.
