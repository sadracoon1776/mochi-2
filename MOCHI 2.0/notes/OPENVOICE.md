# MOCHI's optional local neural voice

## Approved identity: MOCHI Refined Clear Voice 1.0

The owner selected the clean vowel-test WAV rather than the converted voice.
The canonical profile is implemented by `clear_voice_identity()` in
`mochi_model/neural_voice.py`: English Piper Amy medium, 0.95× speed, 22,050 Hz
mono PCM, 0.10 s sentence silence, original verified model hash, no OpenVoice
conversion, no added artificial pitch, noise, EQ or reverb. The exact selected
preview text is retained as the vowel practice preview. Piper synthesis may
vary slightly between renders; the profile defines the voice, not bit-identical
audio.

Select **Restore approved clear voice** to restore the approved speed and engine.
Piper's speed is saved separately from the original synthesizer and OpenVoice
settings. **Vowels in sentences** gives a contextual minimal-pair check in
addition to the isolated vowel test. Do not change the approved acoustic base
without listening to an A/B comparison. Pronunciation-only corrections for
MOCHI and unambiguous numeric SI units such as mL, kg and cm do not change
the text in conversation or the underlying measurement conversions.


- Close the running app. On Windows run `MOCHI.bat --setup-piper` once online.
  In the app folder on Linux use `python mochi_model/bootstrap.py --setup-piper`.
  This installs only the default clear voice. For optional reference conversion,
  explicitly run the same launcher with `--setup-openvoice` instead.
  The regular launcher and offline mode never download these speech components.
- Start with `MOCHI.bat --offline`; open Voice settings, select OpenVoice V2,
  then Voice preview. The two named MP4 files sit beside the primary HTML interface
  (or inside the app directory on signed incremental installations).
- Piper mode uses the same local pronunciation engine without reference conversion.
  It is the default when no engine is explicitly selected, whether or not setup is complete. A local
  pronunciation override corrects MOCHI to “moh-chee”; Vowel practice preview
  reads the vowel names and minimal pairs in the selected voice.
  Original synthesizer mode has no model requirement. No automatic substitution
  between engines occurs if a selected engine fails.
- Reference strength starts at 0.65 and conversion noise at 0.10. Higher strength
  may sound closer to the reference timbre but can distort articulation. Lower
  noise is not a guarantee of eliminating artifacts. The first preview loads
  CPU-only models; expect a delay on low-power computers.

## What is actually trained?

OpenVoice extracts a speaker embedding from each reference, averages them, and
converts locally generated speech. Replacing a reference recalibrates the embedding;
playing the same recordings repeatedly does not train a new speech model. The
Piper base model makes the words and vowels; OpenVoice changes its timbre.
The two short MP4s are useful conditioning references, not a complete speech corpus.

To improve pronunciation and remove converter artifacts permanently, the next
step is a locally fine-tuned or trained speech model using clean, transcribed,
single-speaker **spoken** audio (no backing music, clipping, room noise or effects).
Start with a small diagnostic list, then collect varied natural sentences covering
all English vowels, diphthongs and consonants, with a separate held-out test set.
Use only recordings authorized for voice training. Keep the raw recordings,
training corpus, checkpoints and generated embeddings out of Git.

Diagnostic phrases (record each separately at normal pace):
- A, E, I, O, U. Ah, eh, ee, oh, oo.
- Beat, bit, bet, bat, but, boot, book.
- Cot, caught, coat. Bite, bait, boat, boy, bout.
- She sees three green trees. The red fox sat by the blue door.
- Hello, I'm Mochi. How can I help you today?
- Please tell me when the water is warm enough.

Assess intelligibility with a held-out Vosk transcript, sustained vowel
harmonicity as a rough noise indicator, and actual listening. These objective
metrics are not substitutes for hearing the voice. See the [Piper training guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/TRAINING.md).

## Local dependencies and provenance

- OpenVoice source: user-provided V2 branch, checked against upstream
  [OpenVoice revision 74a1d147](https://github.com/myshell-ai/OpenVoice/tree/74a1d147b17a8c3092dd5430504bd83ef6c7eb23),
  MIT. Only the converter and five supporting Python modules are used; the demo
  and network helpers are not invoked. Two JIT decorators tolerate PyTorch
  versions without that API.
- [Official V2 converter weights/config](https://huggingface.co/myshell-ai/OpenVoiceV2/tree/fd981100305a0e4291f93a9ad169c6d9f7bed54a/converter),
  pinned by SHA-256 in `mochi_model/neural_voice.py`. The weights are large,
  so they are not committed to Git.
- [Piper Amy English medium model and model card](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/en/en_US/amy/medium),
  pinned by SHA-256, downloaded only on explicit setup. Piper TTS and FFmpeg are
  optional separately installed dependencies; their licenses apply independently.
- Weights stay in `data/voice/openvoice/`, excluded from MOCHI's personal-data
  backup. Each asset is verified before model loading. The converter uses
  `weights_only=True`, strict checkpoint keys, CPU inference, and local decoding.
  Speaker embeddings are held only in process memory; no speech or samples are
  submitted to a service.

The reference MP4s already belong to the user's source branch and are renamed
as requested. Private replacement recordings should remain outside Git.
