"""Train MOCHI's native transformer locally; maintain legacy checkpoints.

Byte-token model training is opt-in, writes a separate checkpoint by default,
and measures held-out tail loss or a grouped Q/A validation split. No remote provider or training service is used.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from .corpus import PACKAGE_ROOT, prepare_corpus, web_url_count
from .core import LEGACY_ARCHITECTURE, build_model, require_torch, validate_architecture
from .tokenizer import ByteTokenizer, CharacterTokenizer
from .dataset import read_text, validate_split

DEFAULT_STEPS = 3000
BATCH_SIZE = 32
MAX_CORPUS_BYTES = 20_000_000


def _atomic_file(path, writer):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    os.close(fd)
    try:
        writer(Path(tmp))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def train(corpus_path: Path = PACKAGE_ROOT / "build" / "corpus.txt",
          checkpoint_path: Path = PACKAGE_ROOT / "build" / "mochi_tiny_v1.pt", *,
          steps: int = DEFAULT_STEPS, tokenizer: str = "character", seed: int = 42,
          architecture: dict | None = None, validation_fraction: float = 0.1,
          batch_size: int = BATCH_SIZE, validation_corpus: Path | None = None) -> dict:
    if type(steps) is not int or not 1 <= steps <= 1_000_000:
        raise ValueError("steps must be an integer between 1 and 1,000,000.")
    if type(seed) is not int or not 0 <= seed <= 2**31 - 1:
        raise ValueError("Seed must be a non-negative 32-bit integer.")
    if type(batch_size) is not int or not 1 <= batch_size <= 64:
        raise ValueError("Batch size must be 1–64.")
    if not 0.01 <= validation_fraction <= 0.5:
        raise ValueError("Validation fraction must be between 0.01 and 0.5.")
    architecture = validate_architecture(architecture if architecture is not None else LEGACY_ARCHITECTURE)
    if tokenizer not in {"character", "byte"}:
        raise ValueError("Tokenizer must be character or byte.")
    if tokenizer == "character" and architecture != LEGACY_ARCHITECTURE:
        raise ValueError("Legacy character checkpoints require the legacy architecture; use byte for custom architecture.")
    block = architecture["block_size"]
    if validation_corpus is not None:
        if tokenizer != "byte":
            raise ValueError("Explicit Q/A splits require the byte tokenizer.")
        if (corpus_path.name != "corpus.txt" or checkpoint_path.suffix != ".pt"
                or checkpoint_path.resolve().parent != corpus_path.resolve().parent
                or checkpoint_path.exists() or checkpoint_path.with_suffix(".json").exists()):
            raise ValueError("Explicit splits require a new .pt checkpoint beside corpus.txt.")
    if not corpus_path.is_file():
        if validation_corpus is not None:
            raise FileNotFoundError("Explicit training corpus is missing.")
        prepare_corpus(output_path=corpus_path)
    if corpus_path.stat().st_size > MAX_CORPUS_BYTES:
        raise ValueError("Corpus exceeds the native trainer size limit.")
    corpus_bytes = corpus_path.read_bytes().replace(b"\r\n", b"\n")
    text = corpus_bytes.decode("utf-8")
    if web_url_count(text):
        raise ValueError("Training input contains HTTP/HTTPS addresses. Prepare a clean corpus projection first; original source files were not changed.")
    codec = ByteTokenizer() if tokenizer == "byte" else CharacterTokenizer(sorted(set(text)))
    token_ids = codec.encode(text)
    if len(token_ids) <= block + 1:
        raise ValueError("Corpus is too short for the configured context window.")
    torch, _, F = require_torch()
    torch.manual_seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    encoded = torch.tensor(token_ids, dtype=torch.long)
    validation_size = max(block + 1, int(len(encoded) * validation_fraction))
    # The validation tail never supplies training batches; small datasets can
    # still train but correctly report that evaluation was unavailable.
    validation_hash = None
    if validation_corpus is not None:
        validation_text = read_text(validation_corpus)
        if web_url_count(validation_text):
            raise ValueError("Validation input contains HTTP/HTTPS addresses; prepare a clean validation split.")
        validate_split(text, validation_text)
        validation_hash = hashlib.sha256(validation_text.encode("utf-8")).hexdigest()
        train_data = encoded
        val_data = torch.tensor(codec.encode(validation_text), dtype=torch.long)
        if len(val_data) < 2:
            raise ValueError("Validation data needs at least two tokens.")
    elif len(encoded) - validation_size > block:
        train_data, val_data = encoded[:-validation_size], encoded[-validation_size:]
    else:
        train_data, val_data = encoded, None
    model = build_model(codec.vocab_size, architecture).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    generator = torch.Generator().manual_seed(seed)

    def batch(data, *, evaluation=False):
        rng = torch.Generator().manual_seed(seed + 1) if evaluation else generator
        starts = torch.randint(0, len(data) - block, (batch_size,), generator=rng)
        x = torch.stack([data[i:i + block] for i in starts]).to(device)
        y = torch.stack([data[i + 1:i + block + 1] for i in starts]).to(device)
        return x, y

    def loss_on(data, *, evaluation=False):
        x, y = batch(data, evaluation=evaluation)
        return F.cross_entropy(model(x).reshape(-1, codec.vocab_size), y.reshape(-1))

    def measure():
        if val_data is None:
            return None
        model.eval()
        with torch.inference_mode():
            if validation_corpus is not None:
                # Score every next token once, in bounded non-overlapping
                # context windows. Include the final partial window.
                total = 0.0
                for start in range(0, len(val_data) - 1, block):
                    end = min(start + block, len(val_data) - 1)
                    x = val_data[start:end].unsqueeze(0).to(device)
                    y = val_data[start + 1:start + 1 + x.shape[1]].to(device)
                    total += F.cross_entropy(model(x).reshape(-1, codec.vocab_size), y, reduction="sum").item()
                value = round(total / (len(val_data) - 1), 6)
            else:
                value = round(float(loss_on(val_data, evaluation=True).item()), 6)
        model.train()
        return value

    before_validation = measure()
    model.train()
    losses = []
    for step in range(steps):
        loss = loss_on(train_data)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        if step % 100 == 0 or step == steps - 1:
            losses.append({"step": step + 1, "loss": round(float(loss.item()), 6)})
            print(f"step {step + 1}/{steps}: loss={loss.item():.4f}")
    after_validation = measure()
    evaluation = {"method": "held_out_contiguous_tail_same_seed_batch", "initial_loss": before_validation,
                  "final_loss": after_validation, "training_tokens": len(train_data),
                  "validation_tokens": len(val_data) if val_data is not None else 0,
                  "warning": "Loss on a held-out tail is not evidence of factual accuracy or generalization; repeated corpus text may overlap."}
    if validation_corpus is not None:
        evaluation.update(method="grouped_qa_all_validation_next_tokens",
                          validation_sha256=validation_hash,
                          scored_validation_tokens=len(val_data) - 1,
                          warning="Lexically separated Q/A loss is not a semantic accuracy benchmark.")
    fmt, version = ("mochi-local-byte-gpt", 2) if tokenizer == "byte" else ("mochi-tiny-character-gpt", 1)
    corpus_hash = hashlib.sha256(corpus_bytes).hexdigest()
    checkpoint = {"format": fmt, "format_version": version,
        "architecture": architecture, "model_state_dict": model.cpu().state_dict(),
        "training": {"steps": steps, "batch_size": batch_size, "seed": seed,
                     "corpus_sha256": corpus_hash, "corpus_characters": len(text),
                     "loss_checkpoints": losses, "evaluation": evaluation}}
    if tokenizer == "byte":
        checkpoint["tokenizer"] = {"kind": codec.kind, "vocab_size": codec.vocab_size}
    else:
        checkpoint["vocabulary"] = codec.vocabulary
    _atomic_file(checkpoint_path, lambda path: torch.save(checkpoint, path))
    metadata = {"format": fmt, "format_version": version, "checkpoint": checkpoint_path.name,
                "architecture": architecture, "tokenizer": codec.kind, "corpus_sha256": corpus_hash,
                "steps": steps, "seed": seed, "vocabulary_size": codec.vocab_size,
                "device": str(device), "evaluation": evaluation}
    _atomic_file(checkpoint_path.with_suffix(".json"),
                 lambda path: path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8"))
    return metadata


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=PACKAGE_ROOT / "build" / "corpus.txt")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--validation-corpus", type=Path)
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS)
    parser.add_argument("--tokenizer", choices=("character", "byte"), default="character")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--block-size", type=int, default=LEGACY_ARCHITECTURE["block_size"])
    parser.add_argument("--embed-dim", type=int, default=LEGACY_ARCHITECTURE["embed_dim"])
    parser.add_argument("--heads", type=int, default=LEGACY_ARCHITECTURE["heads"])
    parser.add_argument("--layers", type=int, default=LEGACY_ARCHITECTURE["layers"])
    args = parser.parse_args(argv)
    if args.validation_corpus is not None and (args.checkpoint is None
            or args.checkpoint.resolve().parent != args.corpus.resolve().parent
            or args.checkpoint.exists()
            or args.checkpoint.suffix != ".pt"):
        parser.error("Explicit splits require a new .pt checkpoint in the training corpus directory.")
    out = args.checkpoint or PACKAGE_ROOT / "build" / ("mochi_tiny_v2.pt" if args.tokenizer == "byte" else "mochi_tiny_v1.pt")
    config = {k: getattr(args, k) for k in LEGACY_ARCHITECTURE}
    print(json.dumps(train(args.corpus, out, steps=args.steps, tokenizer=args.tokenizer, seed=args.seed,
                           batch_size=args.batch_size, architecture=config, validation_corpus=args.validation_corpus), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
