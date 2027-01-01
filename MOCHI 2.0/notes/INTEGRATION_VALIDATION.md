# Offline integration and model validation

The canonical `Mochi-2 Interface.html` remains the illustrated interface. The existing loopback server injects its audio/player and bridge scripts. The avatar mouth receives the actual PCM WAV amplitude envelope at the media playback timestamp, with closed-mouth intervals during silence and on stop. This is audio-synchronized two-shape animation, not phoneme-perfect viseme tracking. The original renderer and sprite assets are unchanged.

## Observed verification (2026-12-29)

- Disposable repository/application copy; real `mochi_model/bootstrap.py --offline` launched the native character-v1 checkpoint with the original matching corpus. Health reported `offline_locked: true` and local provider; no Ollama startup.
- The canonical page selected the installed approved **MOCHI Refined Clear Voice** at 0.95x, played actual local Piper PCM at 22,050 Hz, rendered open/closed mouth shapes during audio and closed on stop. A native reply and an Academy lookup were spoken in the browser. Local Vosk transcribed a generated test WAV as "hello i am ready to help". This verifies the software input path rather than physical microphone or speakers on the owner's PC.
- The real Chromium operator smoke exercises the complete primary HTML, memory, plans, rehabilitation, identity, skills, Academy, voice playback, settings and connector controls. No external page requests or page errors in the smoke. Optional direct Ollama cloud API requests tested with synthetic credentials and mocked provider transport; no real API key or paid call used.
- The existing synthetic application acceptance scorecard passed **9/9**, with no Ollama requests. The separate native diagnostic below uses actual checkpoint weights and does not count the application reference helpers as native reasoning.

## Native model diagnostic

Run from the app directory in a prepared environment:

```sh
python -m mochi_model.model.evaluate --output native-evaluation.json --threads 2
python -m mochi_model.model.evaluate_app
```

Existing 24-probe development suite, conservative exact-match scoring:

| Checkpoint | Raw corpus-control (8) | Guarded corpus-control (8) | Raw independent reasoning (8) | Guarded independent reasoning (8) | Guarded explicit abstention (8) |
|---|---:|---:|---:|---:|---:|
| Native v1 | 5 | 8 | 0 | 0 | 8 |
| Native v2 | 0 | 8 | 0 | 0 | 8 |
| Experimental expanded-corpus byte candidate | 0 | 6 | 0 | 0 | 8 |

The candidate used the existing native Q/A records plus a snapshot of 171 Academy Q/A records. Original shipped corpus/checkpoints were not modified. The grouped lexical split contained 372 distinct Q/A records, 298 training and 74 validation. Training used 1200 CPU AdamW steps, seed 42, batch 16, block 128, embedding 64, 4 heads, 2 layers. Validation next-token loss fell from 5.734143 to 1.666639 over 11,017 scored validation tokens, but the candidate did not improve the independent reasoning or existing corpus controls. It was **not promoted or committed**. V1 remains the default checkpoint. No model has demonstrated broad independent reasoning on this diagnostic; use local reference/logic paths for supported tasks and explicit optional local Ollama for broader generation.

The glossary expansion after that candidate's dataset snapshot has additional reference examples; their presence does not itself train weights. Future improvements should test candidate releases on independent tasks and avoid overriding a better working model.

## Connectors

Settings → Connectors: select installed local Ollama or return to native. The optional direct API key resides in process memory (or can be loaded explicitly from `OLLAMA_API_KEY`), never stored in the conversation or backup, and is removed when disabled. Offline lock prevents enabling it. Direct cloud requests go exclusively to the official fixed HTTPS Ollama endpoint, with redirects refused. Only an explicitly previewed, single confirmed question is sent; a key configuration alone sends nothing. The desktop relay remains a separate one-shot option. See https://docs.ollama.com/quickstart.


### Optional Ollama cloud authentication
Local Ollama needs no sign-in or API key. For a cloud-tagged model routed through
the installed Ollama service, sign in using Settings in the Ollama app on
Windows/macOS, or manually run `ollama signin` from a terminal. The installed
Ollama handles its own public SSH identification; MOCHI neither reads those
key files nor probes account sign-in. For direct calls to ollama.com, create
an account API key in the official Ollama key settings. Enter only that API
key into the explicitly available Brain / Settings connector field. The
optional Cloud sign-in help button shows these steps and fixed official links;
nothing opens automatically. SSH public/private-key forms are not accepted as
API credentials. A 401 on an explicitly sent cloud consultation displays
route-specific recovery guidance; it never follows or exposes a provider
supplied sign-in URL, retries the spent send code, or asserts account status.
A 403 is not treated as evidence of missing sign-in. Offline locks remain
unchanged and no credential is required for ordinary local chat.

Official references:
- https://docs.ollama.com/cloud/faq
- https://docs.ollama.com/api/errors
- https://docs.ollama.com/quickstart
