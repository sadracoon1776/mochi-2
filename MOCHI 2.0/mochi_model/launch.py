"""Verify the selected native model, then serve the primary HTML chat UI.

Normal startup never rewrites the corpus or trains weights. An explicit
--retrain produces an isolated candidate for evaluation, not a deployment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path(__file__).resolve().parent
CORPUS = PACKAGE / "build" / "corpus.txt"
CHECKPOINT = PACKAGE / "build" / "mochi_tiny_v1.pt"
METADATA = CHECKPOINT.with_suffix(".json")
MAX_CORPUS_BYTES = 20_000_000


def run_module(module, *args):
    subprocess.run([sys.executable, "-m", module, *args], cwd=ROOT, check=True)


def checkpoint_matches(metadata, corpus_path=CORPUS):
    """Legacy Windows checkpoints hashed CRLF bytes before normalization."""
    if not isinstance(metadata, dict) or not corpus_path.is_file() or corpus_path.stat().st_size > MAX_CORPUS_BYTES:
        return False
    canonical = corpus_path.read_bytes().replace(b"\r\n", b"\n")
    hashes = {hashlib.sha256(canonical).hexdigest(),
              hashlib.sha256(canonical.replace(b"\n", b"\r\n")).hexdigest()}
    return metadata.get("corpus_sha256") in hashes


def prepare_candidate(steps):
    """Separate candidate directory avoids overwriting the deployed model."""
    if not 1 <= steps <= 1_000_000:
        raise ValueError("Training steps must be between 1 and 1,000,000.")
    root = PACKAGE / "build" / "experiments"
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="candidate-", dir=root))
    from . import academy
    from .model import corpus as corpus_tools, dataset
    source = folder / "source-corpus.txt"
    educational = folder / "academy-qa.txt"
    combined = folder / "combined-qa.txt"
    split = folder / "qa"
    # The explicitly requested training operation uses only the fixed
    # project language sources and reviewed bundled lessons, never private
    # household memory or fetched documents.
    corpus_tools.prepare_corpus(output_path=source, require_all=True)
    for book in {row["book"] for row in academy.lessons()}:
        academy._text(book)  # verify catalog size and integrity before export
    academy.export_lessons(educational)
    combined.write_text(dataset.read_text(source).rstrip() + "\n\n" +
                        dataset.read_text(educational), encoding="utf-8", newline="\n")
    dataset.prepare(combined, split)
    corpus = split / "corpus.txt"
    candidate = split / "candidate.pt"
    run_module("mochi_model.model.training", "--corpus", str(corpus),
               "--validation-corpus", str(split / "validation.txt"),
               "--checkpoint", str(candidate), "--tokenizer", "byte",
               "--block-size", "128", "--embed-dim", "64", "--heads", "4",
               "--layers", "2", "--steps", str(steps))
    print(f"Candidate saved separately: {candidate}")
    print("Evaluate it before selecting it. No deployed weights or corpus were changed.")
    return candidate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=3000)
    parser.add_argument("--retrain", action="store_true", help="Build a separate experimental candidate; do not deploy it.")
    args = parser.parse_args(argv)
    if selected := os.environ.get("MOCHI_LOCAL_CHECKPOINT"):
        path = Path(selected)
        if args.retrain:
            print("A custom model is selected. Use the explicit model.training command to train a new checkpoint without overwriting it.")
            return 2
        if not path.is_file():
            print(f"Selected checkpoint does not exist: {path}")
            return 2
        return subprocess.run([sys.executable, "-m", "mochi_model.interface"], cwd=ROOT).returncode
    if args.retrain:
        try:
            prepare_candidate(args.steps)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"Candidate training failed; deployed files remain unchanged: {exc}")
            return 2
        return 0
    try:
        metadata = json.loads(METADATA.read_text(encoding="utf-8")) if METADATA.is_file() and METADATA.stat().st_size <= 100_000 else None
        valid = CHECKPOINT.is_file() and checkpoint_matches(metadata, CORPUS)
    except (OSError, ValueError, UnicodeError):
        valid = False
    if not valid:
        print("The bundled model or matching corpus is missing or changed. Restore the verified pair from your trusted MOCHI checkout.")
        print("Use --retrain only to create a separate candidate for evaluation; startup will not overwrite your model.")
        return 2
    return subprocess.run([sys.executable, "-m", "mochi_model.interface"], cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
