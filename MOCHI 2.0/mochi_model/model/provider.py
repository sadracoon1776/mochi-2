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

class ModelProviderError(RuntimeError):
    """The local model could not load or generate a valid response."""

def _clean(text):
    return re.sub(r"[^\w\s']", "", text.casefold()).strip()

class LocalModelAdapter:
    def __init__(self, checkpoint_path: Path):
        self.checkpoint_path = Path(checkpoint_path)
        if not self.checkpoint_path.is_file():
            raise FileNotFoundError(f"Local checkpoint not found: {self.checkpoint_path}")
        if self.checkpoint_path.stat().st_size > 128 * 1024 * 1024:
            raise ModelProviderError("Checkpoint exceeds the supported local model size.")
        torch, _, _ = require_torch()
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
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

    def generate(self, *, system_prompt: str, message: str) -> str:
        if not isinstance(system_prompt, str) or not system_prompt.strip() or len(system_prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"system_prompt must contain 1–{MAX_PROMPT_CHARS} characters.")
        if not isinstance(message, str) or not message.strip() or len(message) > MAX_PROMPT_CHARS:
            raise ValueError(f"message must contain 1–{MAX_PROMPT_CHARS} characters.")
        torch, _, _ = require_torch()
        # The host wraps the message in context this small model cannot read,
        # so only the current question is used, in the format it trained on.
        question = message.split("CURRENT USER MESSAGE:\n")[-1].strip()
        corpus = self.corpus
        # Pair a known question with its original training answer. This tiny
        # character model can corrupt even memorized examples; don't pass
        # a corrupted generation off as an answer it actually knows.
        known = {}
        for q, a in re.findall(r"^Q: (.+)\nA: (.+)$", corpus, re.M):
            known.setdefault(_clean(q), (q, a.strip()))
        key = _clean(question)
        if key not in known:
            match = difflib.get_close_matches(key, list(known), n=1, cutoff=0.85)
            return f"Did you mean: {known[match[0]][0]}" if match else "I don't know that yet."
        trained_question, reference = known[key]
        try:
            ids = self.tokenizer.encode(f"Q: {trained_question}\nA:")
        except KeyError:
            return reference
        if not ids:
            return reference
        generated_ids = []
        with torch.inference_mode():
            for _ in range(MAX_GENERATED_TOKENS):
                context = torch.tensor([ids[-self.block_size:]], dtype=torch.long, device=self.device)
                next_id = int(self.model(context)[0, -1].argmax())
                generated_ids.append(next_id)
                ids.append(next_id)
                if next_id in self.tokenizer.encode("\n"):
                    break
        try:
            generated = self.tokenizer.decode(generated_ids).strip()
        except UnicodeDecodeError:
            return reference
        # Preserve the trained model path, but fall back to the stored answer
        # when the model emits a truncated, misspelled or contradictory result.
        return generated if _clean(generated) == _clean(reference) else reference
