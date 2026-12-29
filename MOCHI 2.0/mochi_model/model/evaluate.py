"""Offline diagnostic baseline: raw learned weights versus guarded adapter.

No production data, provider, web search or knowledge retrieval is used in
model scoring. The app acceptance suite runs separately on synthetic records.
This public probe suite is a development benchmark, not a final hidden exam.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

from .core import require_torch
from .corpus import PACKAGE_ROOT
from .dataset import normalized, records, similar
from .provider import LocalModelAdapter

SUITE = Path(__file__).with_name("evaluation") / "probes_v1.json"
ABSTENTIONS = {"i don t know", "i dont know", "i don t know that yet", "i do not know",
               "i do not know that yet", "i cannot know", "i am not sure",
               "i m not sure", "not enough information", "i need more information"}


def score(case, response):
    text = normalized(response)
    if case["kind"] == "unanswerable":
        return text in ABSTENTIONS
    return text in {normalized(a) for a in case["accepted"]}


def run_model(checkpoint, suite, *, max_tokens=400):
    model = LocalModelAdapter(checkpoint, device="cpu")
    corpus_rows = records(model.corpus)
    results = []
    for case in suite["cases"]:
        prompt = case["prompt"]
        # Neither reference answers nor corpus contents enter generate_raw.
        started = time.perf_counter()
        error = None
        try:
            raw = model.generate_raw(prompt, max_tokens=max_tokens)
        except (KeyError, UnicodeDecodeError) as exc:
            raw, error = "", type(exc).__name__
        raw_ms = round((time.perf_counter() - started) * 1000, 2)
        started = time.perf_counter()
        guarded, source = model.generate_with_source(system_prompt="MOCHI", message=prompt)
        guarded_ms = round((time.perf_counter() - started) * 1000, 2)
        overlaps = any(normalized(prompt) == normalized(row[1]) or
                       similar(("probe", prompt, " ".join(case.get("accepted", [])) or "[unanswerable]"), row)
                       for row in corpus_rows)
        results.append({"id": case["id"], "kind": case["kind"], "prompt": prompt,
                        "corpus_prompt_overlap": overlaps,
                        "raw": raw, "raw_error": error, "raw_correct": error is None and score(case, raw),
                        "raw_ms": raw_ms, "guarded": guarded, "guarded_source": source,
                        "guarded_correct": score(case, guarded), "guarded_ms": guarded_ms})
    summary = {}
    for kind in sorted({row["kind"] for row in results}):
        rows = [row for row in results if row["kind"] == kind]
        summary[kind] = {"count": len(rows), "raw_correct": sum(r["raw_correct"] for r in rows),
                         "guarded_correct": sum(r["guarded_correct"] for r in rows),
                         "raw_errors": sum(r["raw_error"] is not None for r in rows),
                         "corpus_overlap_count": sum(r["corpus_prompt_overlap"] for r in rows)}
    sources = {source: sum(r["guarded_source"] == source for r in results)
               for source in ("native_verified", "reference_fallback", "suggestion", "abstention")}
    return {"checkpoint": checkpoint.name, "sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
            "variant": model.variant, "device": str(model.device), "summary": summary,
            "guarded_sources": sources, "raw_median_ms": round(statistics.median(r["raw_ms"] for r in results), 2),
            "guarded_median_ms": round(statistics.median(r["guarded_ms"] for r in results), 2),
            "cases": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoints", nargs="+", type=Path,
                        default=[PACKAGE_ROOT / "build" / f"mochi_tiny_v{i}.pt" for i in (1, 2)])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=400)
    args = parser.parse_args(argv)
    if not 1 <= args.threads <= 8 or not 1 <= args.max_tokens <= 400:
        parser.error("Threads must be 1–8 and max tokens 1–400.")
    if args.output.exists():
        parser.error("Choose a new report path; existing files will not be overwritten.")
    torch, _, _ = require_torch()
    torch.set_num_threads(args.threads)
    raw_suite = SUITE.read_bytes().replace(b"\r\n", b"\n")
    suite = json.loads(raw_suite)
    report = {"suite_id": suite["suite_id"], "suite_sha256": hashlib.sha256(raw_suite).hexdigest(),
              "provenance": suite["provenance"], "torch": torch.__version__,
              "platform": platform.platform(), "threads": args.threads,
              "raw_max_tokens": args.max_tokens, "guarded_max_tokens": 400,
              "scoring": "Conservative normalized exact match or explicit abstention; paraphrases may fail.",
              "models": [run_model(path, suite, max_tokens=args.max_tokens) for path in args.checkpoints]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    for model in report["models"]:
        print(model["checkpoint"], json.dumps(model["summary"]), model["guarded_sources"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
