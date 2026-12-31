"""Local checkpoint adapter implementing the host AgentAdapter protocol.

The model has text generation only. It receives the host-composed identity and
context prompt, and has no direct tools, filesystem or network access.
"""
from __future__ import annotations
import difflib
import hashlib
import re
from pathlib import Path
from .core import LEGACY_ARCHITECTURE, build_model, require_torch, validate_architecture
from .tokenizer import from_checkpoint

MAX_PROMPT_CHARS = 20_000
MAX_GENERATED_TOKENS = 400
MAX_INDEXED_CORPUS_CHARS = 256 * 1024
MAX_INDEXED_PAIRS = 4096

class ModelProviderError(RuntimeError):
    """The local model could not load or generate a valid response."""

def _clean(text):
    # Ignore sentence-ending punctuation, not operators, word boundaries or
    # internal punctuation that could distinguish different meanings.
    return " ".join(text.casefold().replace("’", "'").strip().rstrip("?! .").split())

class LocalModelAdapter:
    def __init__(self, checkpoint_path: Path, *, device=None):
        self.checkpoint_path = Path(checkpoint_path)
        if not self.checkpoint_path.is_file():
            raise FileNotFoundError(f"Local checkpoint not found: {self.checkpoint_path}")
        if self.checkpoint_path.stat().st_size > 128 * 1024 * 1024:
            raise ModelProviderError("Checkpoint exceeds the supported local model size.")
        torch, _, _ = require_torch()
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        try:
            checkpoint = torch.load(self.checkpoint_path, map_location=self.device, weights_only=True)
        except TypeError as exc:
            raise ModelProviderError("Installed PyTorch lacks safe weights-only checkpoint loading.") from exc
        except Exception as exc:
            raise ModelProviderError("Local checkpoint could not be safely loaded.") from exc
        try:
            if not isinstance(checkpoint, dict):
                raise ValueError("Invalid checkpoint.")
            architecture = validate_architecture(checkpoint.get("architecture"))
            if checkpoint.get("format_version") == 1 and architecture != LEGACY_ARCHITECTURE:
                raise ValueError("Legacy checkpoint architecture cannot change.")
            self.tokenizer = from_checkpoint(checkpoint)
        except (TypeError, ValueError) as exc:
            raise ModelProviderError("Checkpoint format, tokenizer or architecture is unsupported.") from exc
        corpus_path = self.checkpoint_path.with_name("corpus.txt")
        if not corpus_path.is_file() or corpus_path.stat().st_size > 20_000_000:
            raise ModelProviderError("The local checkpoint needs its bounded corpus.txt.")
        raw_corpus = corpus_path.read_bytes().replace(b"\r\n", b"\n")
        trained_hash = checkpoint.get("training", {}).get("corpus_sha256")
        hashes = {hashlib.sha256(raw_corpus).hexdigest(),
                  hashlib.sha256(raw_corpus.replace(b"\n", b"\r\n")).hexdigest()}
        if trained_hash is not None and trained_hash not in hashes:
            raise ModelProviderError("Corpus does not match checkpoint training provenance; select its original corpus or retrain.")
        self.corpus = raw_corpus.decode("utf-8")
        self.variant = f"{self.tokenizer.kind} / {architecture['layers']} layers / {architecture['embed_dim']} dimensions"
        self.block_size = architecture["block_size"]
        self.model = build_model(self.tokenizer.vocab_size, architecture).to(self.device)
        try:
            self.model.load_state_dict(checkpoint["model_state_dict"], strict=True)
        except Exception as exc:
            raise ModelProviderError("Checkpoint weights do not match the declared architecture.") from exc
        self.model.eval()

    def generate_raw(self, question: str, *, max_tokens: int = MAX_GENERATED_TOKENS) -> str:
        """Greedy native generation without corpus lookup, references or fallback.

        Diagnostic-only: callers must not treat raw output as a verified answer.
        """
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_PROMPT_CHARS:
            raise ValueError("Invalid native prompt.")
        if type(max_tokens) is not int or not 1 <= max_tokens <= MAX_GENERATED_TOKENS:
            raise ValueError("Invalid native generation token budget.")
        torch, _, _ = require_torch()
        ids = self.tokenizer.encode(f"Q: {question}\nA:")
        newline = self.tokenizer.encode("\n")
        generated_ids = []
        with torch.inference_mode():
            for _ in range(max_tokens):
                context = torch.tensor([ids[-self.block_size:]], dtype=torch.long, device=self.device)
                next_id = int(self.model(context)[0, -1].argmax())
                generated_ids.append(next_id)
                ids.append(next_id)
                if next_id in newline:
                    break
        return self.tokenizer.decode(generated_ids).strip()

    def generate(self, *, system_prompt: str, message: str) -> str:
        return self.generate_with_source(system_prompt=system_prompt, message=message)[0]

    def _reference_index(self):
        """Reuse only a bounded, unchanged reference corpus; never cache replies."""
        corpus = self.corpus
        cached = getattr(self, "_cached_reference_index", None)
        if cached is not None and cached[0] is corpus:
            return cached[1]
        known = {}
        ambiguous = set()
        for q, a in re.findall(r"^Q: (.+)\nA: (.+)$", corpus, re.M):
            normalized = _clean(q)
            if normalized in known and _clean(known[normalized][1]) != _clean(a):
                ambiguous.add(normalized)
            known.setdefault(normalized, (q, a.strip()))
        for conflicting in ambiguous:
            known.pop(conflicting, None)
        index = (known, frozenset(ambiguous), tuple((k, len(k)) for k in known))
        if len(corpus) <= MAX_INDEXED_CORPUS_CHARS and len(known) + len(ambiguous) <= MAX_INDEXED_PAIRS:
            self._cached_reference_index = (corpus, index)
        else:
            self._cached_reference_index = None
        return index

    def generate_with_source(self, *, system_prompt: str, message: str) -> tuple[str, str]:
        """Same guarded product answer, plus honest diagnostic attribution."""
        if not isinstance(system_prompt, str) or not system_prompt.strip() or len(system_prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"system_prompt must contain 1–{MAX_PROMPT_CHARS} characters.")
        if not isinstance(message, str) or not message.strip() or len(message) > MAX_PROMPT_CHARS:
            raise ValueError(f"message must contain 1–{MAX_PROMPT_CHARS} characters.")
        context, marker, user = message.partition("\n\nCURRENT USER MESSAGE:\n")
        question = (user if marker else message).strip()
        # A nested marker remains literal user text, never a new question.
        if "CURRENT USER MESSAGE:" in question:
            return "I don't know that yet.", "abstention"
        known, ambiguous, keys = self._reference_index()
        key = _clean(question)
        if key in ambiguous:
            return "I don't know that yet.", "abstention"
        if key not in known:
            # SequenceMatcher cannot reach the cutoff if even the theoretical
            # maximum ratio for these two lengths is below it.
            candidates = [k for k, length in keys
                          if not (len(key) + length) or
                          2.0 * min(len(key), length) / (len(key) + length) >= 0.85]
            match = difflib.get_close_matches(key, candidates, n=1, cutoff=0.85)
            return (f"Did you mean: {known[match[0]][0]}", "suggestion") if match else ("I don't know that yet.", "abstention")
        trained_question, reference = known[key]
        try:
            generated = self.generate_raw(trained_question, max_tokens=MAX_GENERATED_TOKENS)
        except (KeyError, UnicodeDecodeError):
            return reference, "reference_fallback"
        if _clean(generated) == _clean(reference):
            return generated, "native_verified"
        return reference, "reference_fallback"
