"""Prepare the model, then serve the primary Mochi-2 Interface.html chat UI."""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path(__file__).resolve().parent
CORPUS = PACKAGE / "build" / "corpus.txt"
CHECKPOINT = PACKAGE / "build" / "mochi_tiny_v1.pt"
METADATA = CHECKPOINT.with_suffix(".json")

def run_module(module, *args):
    subprocess.run([sys.executable, "-m", module, *args], cwd=ROOT, check=True)

def checkpoint_matches(metadata, corpus_path=CORPUS):
    """Legacy Windows checkpoints hashed CRLF bytes before normalization."""
    if not isinstance(metadata, dict):
        return False
    canonical = corpus_path.read_bytes().replace(b"\r\n", b"\n")
    hashes = {hashlib.sha256(canonical).hexdigest(),
              hashlib.sha256(canonical.replace(b"\n", b"\r\n")).hexdigest()}
    return metadata.get("corpus_sha256") in hashes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=3000)
    parser.add_argument("--retrain", action="store_true")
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
    run_module("mochi_model.model.corpus")
    checkpoint_metadata = {}
    if METADATA.is_file():
        try: checkpoint_metadata = json.loads(METADATA.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError): checkpoint_metadata = {}
    changed = not checkpoint_matches(checkpoint_metadata, CORPUS)
    if args.retrain or not CHECKPOINT.exists() or changed or not METADATA.is_file():
        print("MOCHI model corpus changed or checkpoint missing; training the uppercase model.")
        run_module("mochi_model.model.training", "--steps", str(args.steps))
    # The server explains its own failures, so don't bury that under a traceback
    return subprocess.run([sys.executable, "-m", "mochi_model.interface"], cwd=ROOT).returncode
if __name__ == "__main__":
    raise SystemExit(main())
