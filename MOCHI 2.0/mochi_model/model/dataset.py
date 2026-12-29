"""Build a separate native Q/A training and validation dataset, offline.

Only explicit Q/A paragraphs are included. The original corpus and checkpoint
are never modified. Groups of similar prompts or identical answers stay together.
This mechanical safeguard does not establish semantic independence.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import random
import re
from pathlib import Path

MAX_RECORDS = 1000
MAX_FIELD_CHARS = 500
MAX_BYTES = 2_000_000
QUESTION_SIMILARITY = 0.85


def normalized(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def records(text):
    source = "unattributed"
    found = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        lines = paragraph.splitlines()
        for line in lines:
            if line.startswith("[Source: ") and line.endswith("]"):
                source = line[9:-1]
        for question, answer in re.findall(r"^Q: (.+)\nA: (.+)$", paragraph, re.M):
            if max(map(len, (source, question, answer))) > MAX_FIELD_CHARS:
                raise ValueError("Q/A field exceeds the bounded grouping limit.")
            if not normalized(question) or not normalized(answer):
                raise ValueError("Q/A questions and answers must contain words.")
            found.append((source, question.strip(), answer.strip()))
            if len(found) > MAX_RECORDS:
                raise ValueError("Too many Q/A records for bounded pairwise grouping.")
    return found


def similar(left, right):
    a, b = normalized(left[1]), normalized(right[1])
    return (a == b or normalized(left[2]) == normalized(right[2])
            or max(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(),
                   difflib.SequenceMatcher(None, b, a, autojunk=False).ratio()) >= QUESTION_SIMILARITY)


def grouped_split(text, *, seed=42, fraction=0.2):
    if not 0.05 <= fraction <= 0.5:
        raise ValueError("Validation fraction must be between .05 and .5.")
    rows = records(text)
    unique = {}
    for row in rows:
        unique.setdefault((normalized(row[1]), normalized(row[2])), row)
    rows = list(unique.values())
    parent = list(range(len(rows)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, left in enumerate(rows):
        for j in range(i):
            if similar(left, rows[j]):
                parent[root(i)] = root(j)
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(root(i), []).append(row)
    groups = list(groups.values())
    if len(groups) < 2:
        raise ValueError("Need at least two independent Q/A groups.")
    random.Random(seed).shuffle(groups)
    validation, training = [], []
    target = max(1, round(len(rows) * fraction))
    for i, group in enumerate(groups):
        if len(validation) < target and i < len(groups) - 1:
            validation.extend(group)
        else:
            training.extend(group)
    return training, validation, {"input_records": len(records(text)),
        "unique_records": len(rows), "groups": len(groups),
        "training_records": len(training), "validation_records": len(validation),
        "seed": seed, "target_fraction": fraction, "question_similarity": QUESTION_SIMILARITY}


def render(rows):
    return "\n\n".join(f"[Source: {source}]\nQ: {q}\nA: {a}" for source, q, a in rows) + "\n"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_text(path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Q/A dataset exceeds size limit.")
    return path.read_text(encoding="utf-8")


def prepare(source, output, *, seed=42, fraction=0.2):
    text = read_text(source)
    training, validation, manifest = grouped_split(text, seed=seed, fraction=fraction)
    train_text, val_text = render(training), render(validation)
    manifest.update({"schema_version": 1, "source_sha256": digest(text),
        "train_sha256": digest(train_text), "validation_sha256": digest(val_text),
        "warning": "Exact Q/A deduplication and lexical groups only. Inspect semantic overlap before training."})
    # Fail rather than overwrite a shipped corpus, existing dataset or model.
    output.mkdir(parents=True, exist_ok=False)
    for filename, content in (("corpus.txt", train_text), ("validation.txt", val_text),
                             ("split.json", json.dumps(manifest, indent=2) + "\n")):
        (output / filename).write_text(content, encoding="utf-8", newline="\n")
    return manifest


def validate_split(training, validation):
    train_rows, val_rows = records(training), records(validation)
    if not train_rows or not val_rows:
        raise ValueError("Both datasets must contain Q/A examples.")
    # Reject arbitrary non-Q/A text in explicit splits rather than silently
    # treating it as protected holdout. Both must use the canonical renderer.
    if render(train_rows).strip() != training.strip() or render(val_rows).strip() != validation.strip():
        raise ValueError("Explicit splits must be canonical Q/A datasets produced by dataset.py.")
    if any(similar(a, b) for a in train_rows for b in val_rows):
        raise ValueError("Training and validation contain overlapping Q/A groups.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--fraction", type=float, default=.2)
    args = parser.parse_args(argv)
    print(json.dumps(prepare(args.corpus, args.output, seed=args.seed, fraction=args.fraction), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
