# Optional Italian Piper voice

The existing English Amy voice is retained unchanged. Italian read-aloud uses a separate official Paola model, Italian locale `it_IT`, 22,050 Hz, espeak voice `it`, with no English pronunciation overrides. Latin and Sumerian speech are not supported.

Upstream: [rhasspy/piper-voices, immutable revision b35e8d70c72a6e090b48d2886a80bce91d8a9593](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/it/it_IT/paola/medium). The upstream model card identifies a CC0 Italian dataset at [OHF-Voice/voice-datasets](https://github.com/OHF-Voice/voice-datasets), a single speaker, medium quality, and Piper 1.5 or higher. The repository advertises MIT. The card documents its English base-model fine-tuning; it is an Italian Paola voice, not the user's original Amy voice or a cloned MOCHI persona.

Only the small configuration and model card were fetched and hashed during development. The model's SHA-256 and length are pinned from the publisher's LFS metadata at the same immutable revision; the installer checks the actual bytes before admitting the model:

| File | Bytes | SHA-256 |
|---|---:|---|
| it_IT-paola-medium.onnx | 63221984 | f9b8658aa8c01f8280aa88488f6e7643a639b6225a81514c40440a01f6364a20 |
| it_IT-paola-medium.onnx.json | 6114 | 10e46e8534dd2d4051f1534ba6542f189f854454acea44a6d45ff464a83260fa |
| MODEL_CARD (stored as PIPER_IT_MODEL_CARD) | 452 | 5213acedfdf04bacd511b8635697741a753aac40b769e64d9c52a58b56f78950 |

Explicit Italian voice setup verifies all three files and a short local speech WAV before restarting. No automatic download, no cloud voice, and no fallback to English when Italian speech is requested. The live Windows installation and accent listening quality still require a separate check.

## Local smoke verification

In a disposable Linux environment, Piper 1.9.3 with ONNX Runtime 1.32.0 loaded the
exact pinned model, config, and card (SHA-256 verified). With MOCHI_OFFLINE_LOCK=1
and English Amy absent, the synthetic sentence ‘Ciao, sono Mochi. Come stai oggi?’
produced mono PCM16 at 22,050 Hz (50,688 frames, 2.30 seconds). This verifies
actual local synthesis on that environment, not accent quality, Windows hardware
performance, or general Italian conversation/translation fluency.
