"""Offline, experimental native latent-path training using MOCHI's transformer.

A small categorical latent variable is learned from question/answer pairs.
Exact marginalization over at most four paths avoids a separate RL stack.
No references enter inference, no model is promoted, no network is used.
This is not the full published NRT algorithm or a general reasoning benchmark.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import random
import time
from dataclasses import dataclass
from pathlib import Path

from .core import build_model, require_torch

ARCHITECTURE = {"block_size": 64, "embed_dim": 48, "heads": 4, "layers": 2}
PATH_IDS = (1, 2, 3, 4)  # nonprinting byte IDs, learned rather than assigned meanings
VOCAB_SIZE = 256


@dataclass(frozen=True)
class Example:
    family: str
    group: tuple[int, ...]
    question: str
    answer: str


def split_examples(seed=42):
    """All operand permutations and expression families share a held-out group.

    A second test changes the wording of held-out questions. Missing-input
    examples are included, but are not an open-domain uncertainty benchmark.
    """
    groups = sorted(set(tuple(sorted(xs)) for xs in itertools.product(range(5), repeat=3)))
    random.Random(seed).shuffle(groups)
    held = set(groups[:max(1, len(groups) // 5)])
    train, test, transfer = [], [], []
    for a, b, c in itertools.product(range(5), repeat=3):
        group = tuple(sorted((a, b, c)))
        expressions = (
            ("add_multiply", f"({a}+{b})*{c}", (a + b) * c),
            ("multiply_add", f"({a}*{b})+{c}", a * b + c),
            ("subtract_add", f"({a}-{b})+{c}", a - b + c),
            ("add_subtract", f"({a}+{b})-{c}", a + b - c),
        )
        for family, expression, value in expressions:
            answer = str(value % 5)
            example = Example(family, group, f"{expression} mod 5", answer)
            (test if group in held else train).append(example)
            if group in held:
                transfer.append(Example(family, group, f"remainder of {expression} by 5?", answer))
    # Missing last operand: split by pair, not by arbitrary hidden value.
    # Do not include the answer in the question.
    pairs = list(itertools.combinations_with_replacement(range(5), 2))
    random.Random(seed + 1).shuffle(pairs)
    missing_held = set(pairs[:3])
    for a, b in itertools.product(range(5), repeat=2):
        group = tuple(sorted((a, b)))
        expression = f"({a}+{b})+?"
        row = Example("missing", group, f"{expression} mod 5", "?")
        (test if group in missing_held else train).append(row)
        if group in missing_held:
            transfer.append(Example("missing", group, f"remainder of {expression} by 5?", "?"))
    return train, test, transfer


def split_logic_examples(seed=42, *, diversify=False):
    """Different, predeclared relational/compositional QA task.

    Split by unordered triples; test different wording of the same held-out
    facts. A model sees only the input and one-byte answer (Y/N/?).
    """
    groups = sorted(set(tuple(sorted(xs)) for xs in itertools.product(range(7), repeat=3)))
    random.Random(seed).shuffle(groups)
    held = set(groups[:len(groups) // 5])
    train, test, transfer = [], [], []
    for a, b, c in itertools.product(range(7), repeat=3):
        group = tuple(sorted((a, b, c)))
        relations = (
            ("ordered", f"{a}<{b} and {b}<{c}", a < b < c),
            ("either", f"{a}<{b} or {b}<{c}", a < b or b < c),
            ("equal", f"{a}={b} or {b}={c}", a == b or b == c),
            ("mixed", f"{a}>{b} or {b}<{c}", a > b or b < c),
        )
        for family, expr, value in relations:
            answer = "Y" if value else "N"
            row = Example(family, group, f"True: {expr}?", answer)
            (test if group in held else train).append(row)
            if group in held:
                transfer.append(Example(family, group, f"Is {expr} true?", answer))
            elif diversify:
                for wording in (f"Does {expr} hold?", f"Truth of {expr}?", f"Check whether {expr}."):
                    train.append(Example(family, group, wording, answer))
    return train, test, transfer


def encode(rows, torch):
    prompts = [list(f"Q: {r.question}\nA:".encode("utf-8")) for r in rows]
    lengths = torch.tensor([len(p) for p in prompts], dtype=torch.long)
    if max(lengths) + 1 > ARCHITECTURE["block_size"]:
        raise ValueError("Prompt exceeds the experiment context budget.")
    width = max(lengths).item()
    inputs = torch.tensor([p + [0] * (width - len(p)) for p in prompts], dtype=torch.long)
    targets = torch.tensor([ord(r.answer) for r in rows], dtype=torch.long)
    return inputs, lengths, targets


def predict(model, inputs, lengths, *, latent, torch):
    """Return full-vocabulary answer log probabilities and optional path data.

    All positions used for scoring precede padding in the causal model. The
    paths are opaque learned byte tokens, not interpretable scratchpad text.
    """
    F = torch.nn.functional
    rows = torch.arange(inputs.size(0), device=inputs.device)
    logits = model(inputs)[rows, lengths - 1]
    direct = F.log_softmax(logits, dim=-1)
    if not latent:
        return direct, None, None
    path_ids = torch.tensor(PATH_IDS, device=inputs.device)
    priors = F.log_softmax(logits[:, path_ids], dim=-1)
    n, width = inputs.shape
    expanded = F.pad(inputs, (0, 1)).unsqueeze(1).expand(-1, len(PATH_IDS), -1).clone()
    expanded[rows[:, None], torch.arange(len(PATH_IDS), device=inputs.device)[None, :], lengths[:, None]] = path_ids
    path_logits = model(expanded.reshape(n * len(PATH_IDS), width + 1))
    path_logits = path_logits[torch.arange(n * len(PATH_IDS), device=inputs.device), lengths.repeat_interleave(len(PATH_IDS))]
    conditional = F.log_softmax(path_logits.reshape(n, len(PATH_IDS), VOCAB_SIZE), dim=-1)
    mixture = torch.logsumexp(priors[:, :, None] + conditional, dim=1)
    return mixture, priors, conditional


def loss(model, inputs, lengths, targets, *, latent, torch):
    log_probs, priors, _ = predict(model, inputs, lengths, latent=latent, torch=torch)
    result = torch.nn.functional.nll_loss(log_probs, targets)
    if priors is not None:
        # Encourage diverse aggregate usage, not arbitrary assigned trace labels.
        average_prior = priors.exp().mean(dim=0)
        kl_uniform = (average_prior * (average_prior.clamp_min(1e-9).log() + math.log(len(PATH_IDS)))).sum()
        result = result + 0.02 * kl_uniform
    return result


def evaluate(model, rows, *, latent, torch, batch=32):
    counts = {}
    total_loss = 0.0
    path_mass = torch.zeros(len(PATH_IDS))
    oracle = single = 0
    started = time.perf_counter()
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(rows), batch):
            subset = rows[start:start + batch]
            inputs, lengths, targets = encode(subset, torch)
            probs, priors, conditionals = predict(model, inputs, lengths, latent=latent, torch=torch)
            total_loss += torch.nn.functional.nll_loss(probs, targets, reduction="sum").item()
            correct = probs.argmax(dim=-1).eq(targets)
            for row, passed in zip(subset, correct.tolist()):
                entry = counts.setdefault(row.family, {"correct": 0, "count": 0})
                entry["correct"] += int(passed)
                entry["count"] += 1
            if priors is not None:
                path_mass += priors.exp().sum(dim=0)
                path_answers = conditionals.argmax(dim=-1)
                oracle += path_answers.eq(targets[:, None]).any(dim=1).sum().item()
                single += path_answers[torch.arange(len(subset)), priors.argmax(dim=-1)].eq(targets).sum().item()
    result = {"correct": sum(x["correct"] for x in counts.values()), "count": len(rows),
              "answer_nll": round(total_loss / len(rows), 6), "families": counts,
              "milliseconds_per_question": round(1000 * (time.perf_counter() - started) / len(rows), 4)}
    if latent:
        usage = path_mass / len(rows)
        result.update(path_usage=[round(v, 5) for v in usage.tolist()],
                      effective_paths=round(math.exp(-(usage * usage.clamp_min(1e-9).log()).sum().item()), 4),
                      highest_prior_path_correct=single, oracle_any_path_correct=oracle)
    return result


def run(output: Path, *, steps=400, seed=42, threads=2, batch_size=24, dataset="arithmetic"):
    if not 1 <= steps <= 5000 or not 1 <= threads <= 8 or not 1 <= batch_size <= 64 or not 0 <= seed < 2**31:
        raise ValueError("Experiment limits exceeded.")
    if dataset not in {"arithmetic", "logic", "logic-diverse"}:
        raise ValueError("Unknown experiment dataset.")
    # Require a fresh experimental directory, never overwrite checkpoints.
    if output.exists():
        raise FileExistsError("Choose a new experiment directory.")
    output.mkdir(parents=True)
    torch, _, _ = require_torch()
    torch.set_num_threads(threads)
    train, test, transfer = (split_examples(seed) if dataset == "arithmetic" else
                             split_logic_examples(seed, diversify=dataset == "logic-diverse"))
    x, lengths, y = encode(train, torch)
    report = {"kind": "native-latent-path-v1", "architecture": ARCHITECTURE,
              "seed": seed, "dataset": dataset, "steps_per_variant": steps, "threads": threads,
              "batch_size": batch_size, "path_count": len(PATH_IDS),
              "scope": ("Synthetic modular arithmetic and missing operands" if dataset == "arithmetic" else "Synthetic relational propositions") + "; opaque latent codes, not natural-language traces.",
              "metrics": "Full byte-vocabulary argmax exact match; oracle-any-path is diagnostic, not deployable accuracy.",
              "train_count": len(train), "test_count": len(test), "transfer_count": len(transfer),
              "dataset_sha256": hashlib.sha256(json.dumps([[r.family, r.group, r.question, r.answer] for r in train + test + transfer]).encode()).hexdigest(),
              "variants": {}}
    for latent in (False, True):
        name = "latent" if latent else "direct"
        torch.manual_seed(seed)
        rng = torch.Generator().manual_seed(seed + 1)
        model = build_model(VOCAB_SIZE, ARCHITECTURE)
        optimizer = torch.optim.AdamW(model.parameters(), lr=0.002)
        started = time.perf_counter()
        model.train()
        for step in range(steps):
            indices = torch.randint(len(train), (batch_size,), generator=rng)
            objective = loss(model, x[indices], lengths[indices], y[indices], latent=latent, torch=torch)
            optimizer.zero_grad(set_to_none=True)
            objective.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            if step % 100 == 0 or step == steps - 1:
                print(f"{name} step {step+1}/{steps}: {objective.item():.4f}", flush=True)
        elapsed = time.perf_counter() - started
        path = output / f"{name}.pt"
        # Explicitly experimental format: incompatible with the production
        # adapter until a separately reviewed migration and evaluation.
        torch.save({"format": "mochi-experimental-latent-path-v1", "latent": latent,
                    "architecture": ARCHITECTURE, "model_state_dict": model.state_dict()}, path)
        report["variants"][name] = {
            "checkpoint_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size, "training_seconds": round(elapsed, 2),
            "held_out": evaluate(model, test, latent=latent, torch=torch),
            "wording_transfer": evaluate(model, transfer, latent=latent, torch=torch)}
    report["promoted"] = False
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--steps", type=int, default=400)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=24)
    parser.add_argument("--dataset", choices=("arithmetic", "logic", "logic-diverse"), default="arithmetic")
    args = parser.parse_args(argv)
    print(json.dumps(run(args.output, steps=args.steps, seed=args.seed,
                         threads=args.threads, batch_size=args.batch_size, dataset=args.dataset), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
