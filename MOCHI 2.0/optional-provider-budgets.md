# Optional provider spending limits (local operator settings)
MOCHI's native model is independent of these limits. Ordinary chat does not enable network providers or local Ollama by itself; existing consent and route controls are unchanged. These environment variables are optional local launch settings, not prompts and not authority granted to a model.

| Variable | Default | Meaning |
|---|---:|---|
| MOCHI_PROVIDER_MAX_CALLS | 4 | Maximum attempted local/cloud provider chat requests in a single chat turn, including transport retries. 0 disables provider requests. |
| MOCHI_PROVIDER_MAX_INPUT_BYTES | 100000 | Cumulative UTF-8 message-content bytes allowed per turn. No truncation of evidence or identity; if a whole request does not fit, do not send it. |
| MOCHI_PROVIDER_CHAT_MAX_TOKENS | 500 | Output token limit requested from Ollama for ordinary generation (0 disables optional generation). Internal review receives up to twice this amount, never above 1000. |
| MOCHI_PROVIDER_MAX_OUTPUT_TOKENS | 3000 | Sum of output-token reservations per turn, including failed attempts. A review that will not fit is not sent. |
| MOCHI_API_MAX_INPUT_BYTES | unset | Optional OpenAI-compatible separate adapter input-content byte ceiling (per request). |
| MOCHI_API_MAX_OUTPUT_TOKENS | unset | Optional OpenAI-compatible adapter max_tokens request limit, supported endpoint required. |

Defaults preserve the existing generation and retry allowances. Example conservative local setting: 2 attempts, 16000 input bytes, 128 output tokens per chat and 384 output reservations per turn. Use zero calls to disable optional inference without disabling native functions.

UTF-8 bytes are not exact token counts. The provider may tokenize differently, add chat template tokens, reuse cached prefixes, or fail to report usage. MOCHI reserves output requests before transport; it cannot guarantee that a nonconforming provider honors the requested maximum. Actual provider-reported input and output tokens remain visible in the existing read-only runtime metrics. This is a per-turn limit, not a daily/monthly account spending cap. It does not change the separate requirement to enable an optional provider explicitly.
