"""OpenAI-compatible chat-completions adapter for MOCHI.

The adapter implements the existing AgentAdapter contract. MOCHI owns identity,
memory, prompts, objectives, and permissions; this class only turns one bounded
prompt into one text response. It does not grant tools or perform actions.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit


MAX_RESPONSE_BYTES = 1_000_000
MAX_PROMPT_CHARS = 20_000
DEFAULT_TIMEOUT_SECONDS = 30


class ModelProviderError(RuntimeError):
    """A model endpoint could not provide a valid response."""


class OpenAICompatibleAdapter:
    """Text-generation adapter for endpoints implementing /chat/completions."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("A model base URL is required.")
        parsed = urlsplit(base_url.strip())
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Model base URL must be an HTTPS URL without credentials, query, or fragment.")
        if not isinstance(model, str) or not model.strip() or len(model) > 200:
            raise ValueError("Model name must contain 1–200 characters.")
        if not isinstance(api_key, str) or not api_key.strip() or len(api_key) > 4096:
            raise ValueError("A valid API key is required.")
        if (
            not isinstance(timeout_seconds, int)
            or isinstance(timeout_seconds, bool)
            or not 1 <= timeout_seconds <= 120
        ):
            raise ValueError("Timeout must be an integer between 1 and 120 seconds.")

        self.endpoint = base_url.strip().rstrip("/") + "/chat/completions"
        self.model = model.strip()
        self._api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds
        from .runtime_telemetry import ApiUsageObservation
        self._usage = ApiUsageObservation()

    def usage_summary(self):
        return self._usage.snapshot()

    @classmethod
    def from_environment(cls) -> "OpenAICompatibleAdapter":
        """Load provider settings from environment variables, never repository files."""
        return cls(
            base_url=os.environ.get("MOCHI_MODEL_BASE_URL", ""),
            model=os.environ.get("MOCHI_MODEL_NAME", ""),
            api_key=os.environ.get("MOCHI_MODEL_API_KEY", ""),
        )

    def generate(self, *, system_prompt: str, message: str) -> str:
        """Generate one bounded response; provider output remains plain untrusted text."""
        for name, value in (("system_prompt", system_prompt), ("message", message)):
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_PROMPT_CHARS:
                raise ValueError(f"{name} must contain 1–{MAX_PROMPT_CHARS} characters.")

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ],
            "stream": False,
        }
        limit = os.environ.get("MOCHI_API_MAX_OUTPUT_TOKENS")
        if limit is not None:
            if not limit.isascii() or not limit.isdecimal() or not 1 <= len(limit) <= 5 or not 1 <= int(limit) <= 8192:
                raise ValueError("Invalid optional API output-token budget.")
            payload["max_tokens"] = int(limit)
        input_limit = os.environ.get("MOCHI_API_MAX_INPUT_BYTES")
        if input_limit is not None:
            if not input_limit.isascii() or not input_limit.isdecimal() or not 1 <= len(input_limit) <= 6 or not 1 <= int(input_limit) <= 100000:
                raise ValueError("Invalid optional API input-byte budget.")
            if sum(len(v.encode("utf-8")) for v in (system_prompt,message)) > int(input_limit):
                self._usage.blocked()
                raise ModelProviderError("Optional API input-byte budget exhausted.")
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        started = time.perf_counter_ns()
        decoded = None
        outcome = "response_rejected"
        length_rejected = False
        try:
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw = response.read(MAX_RESPONSE_BYTES + 1)
            except urllib.error.HTTPError as exc:
                # Never include provider response bodies or request headers in errors:
                # they may contain sensitive material.
                outcome = "transport_failure"
                raise ModelProviderError(f"Model endpoint returned HTTP {exc.code}.") from None
            except (urllib.error.URLError, TimeoutError, OSError):
                outcome = "transport_failure"
                raise ModelProviderError("Model endpoint could not be reached.") from None

            if len(raw) > MAX_RESPONSE_BYTES:
                raise ModelProviderError("Model response exceeded the 1 MB limit.")
            try:
                decoded = json.loads(raw.decode("utf-8"))
                choice = decoded["choices"][0]
                if not isinstance(choice,dict):
                    raise TypeError("Invalid choice.")
                if choice.get("finish_reason") == "length":
                    length_rejected = True
                    raise ModelProviderError("Provider response reached its configured generation limit.")
                content = choice["message"]["content"]
            except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError):
                raise ModelProviderError("Model endpoint returned an invalid chat-completions response.") from None
            if not isinstance(content, str) or not content.strip():
                raise ModelProviderError("Model endpoint returned an empty text response.")
            if len(content) > MAX_PROMPT_CHARS:
                raise ModelProviderError("Model response exceeded MOCHI's 20,000-character limit.")
            outcome = "completed"
            return content.strip()
        finally:
            self._usage.record(decoded,duration_us=max(0,(time.perf_counter_ns()-started)//1000),
                               outcome=outcome,length_rejected=length_rejected)
