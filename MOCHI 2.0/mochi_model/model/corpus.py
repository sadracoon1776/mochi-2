"""Corpus preparation owned by uppercase MOCHI; source files remain read-only."""
from __future__ import annotations
import argparse, hashlib, json, os, re, tempfile
from pathlib import Path
from typing import Iterable

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
# Conversation files only: large books would drown out the chat examples
DEFAULT_SOURCES = ("input.txt", "grammar.txt", "mochi_chat.txt", "mochi_qa.txt")
MAX_SOURCE_BYTES = 20_000_000
MAX_PARAGRAPHS = 100_000
MIN_CORPUS_CHARS = 1000
WEB_URL = re.compile(r"https?://", re.I)

def web_url_count(text: str) -> int:
    """Count literal HTTP(S) markers, not evidence or permissions."""
    return len(WEB_URL.findall(text))

def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def _read_source(path: Path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError(f"Source exceeds {MAX_SOURCE_BYTES} bytes: {path.name}")
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Source is not valid UTF-8: {path.name}") from exc
    if "\x00" in text:
        raise ValueError(f"Source contains binary data: {path.name}")
    text = re.sub(r"[\t ]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, {"name": path.name, "sha256": _digest(raw), "bytes": len(raw), "characters": len(text)}

def _paragraphs(text: str) -> Iterable[str]:
    for part in re.split(r"\n\s*\n", text):
        if part.strip():
            yield part.strip()

def _atomic_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def prepare_corpus(source_dir: Path = PACKAGE_ROOT, output_path: Path = PACKAGE_ROOT / "build" / "corpus.txt",
                   manifest_path: Path | None = None, sources: tuple[str, ...] = DEFAULT_SOURCES, *, require_all: bool = False) -> dict:
    output_path = output_path.resolve()
    manifest_path = (manifest_path or output_path.with_name("corpus_manifest.json")).resolve()
    source_dir = source_dir.resolve()
    if len(sources) != len(set(sources)) or any(not re.fullmatch(r"[A-Za-z0-9_-]+\.txt", name) for name in sources):
        raise ValueError("Training source names must be unique local .txt filenames.")
    inputs = {(source_dir / name).resolve() for name in sources}
    if output_path == manifest_path or output_path in inputs or manifest_path in inputs:
        raise ValueError("Corpus and manifest destinations must not replace training sources or each other.")
    seen, records, source_records, missing = {}, [], [], []
    provenance, excluded = [], []
    total_bytes = paragraph_count = 0
    for filename in sources:
        path = source_dir / filename
        if path.is_symlink():
            raise ValueError(f"Training source must be a regular local file: {filename}")
        if not path.is_file():
            missing.append(filename); continue
        text, metadata = _read_source(path); source_records.append(metadata)
        total_bytes += metadata["bytes"]
        if total_bytes > MAX_SOURCE_BYTES:
            raise ValueError("Combined training sources exceed the corpus byte limit.")
        if not text:
            missing.append(filename)
            continue
        usable = 0
        for ordinal, paragraph in enumerate(_paragraphs(text), 1):
            paragraph_count += 1
            if paragraph_count > MAX_PARAGRAPHS:
                raise ValueError("Too many training paragraphs.")
            if links := web_url_count(paragraph):
                # Keep source bytes intact. Removing just a URL from a Q/A
                # paragraph could fabricate an empty or misleading answer.
                # Omit the complete paragraph and retain its source location
                # and digest for deliberate offline curation.
                excluded.append({"source": filename, "paragraph": ordinal,
                                 "sha256": _digest(paragraph.encode("utf-8")), "url_count": links})
                continue
            usable += 1
            # Ignore whitespace differences, but preserve capitalization and
            # punctuation: "Polish" and "polish" may mean different things.
            key = re.sub(r"\s+", " ", paragraph)
            origin = {"source": filename, "paragraph": ordinal, "sha256": _digest(paragraph.encode("utf-8"))}
            if key not in seen:
                seen[key] = len(records)
                records.append((filename, paragraph))
                provenance.append({"corpus_paragraph": len(records), "origins": [origin]})
            else:
                provenance[seen[key]]["origins"].append(origin)
        if not usable:
            missing.append(filename)
    if require_all and missing:
        raise ValueError("Required training sources missing or empty: " + ", ".join(missing))
    if not records:
        raise ValueError("No usable MOCHI model training sources were found.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    corpus = "\n".join(f"\n\n[Source: {name}]\n{paragraph}" for name, paragraph in records).strip() + "\n"
    if len(corpus.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ValueError("Prepared corpus exceeds the training byte limit.")
    if len(corpus) < MIN_CORPUS_CHARS:
        raise ValueError(f"Prepared corpus has {len(corpus)} characters; at least {MIN_CORPUS_CHARS} are required.")
    manifest = {"schema_version": 2, "corpus_file": output_path.name,
        "corpus_sha256": _digest(corpus.encode("utf-8")), "corpus_characters": len(corpus),
        "unique_paragraphs": len(records), "sources": source_records, "missing_sources": missing,
        "paragraph_provenance": provenance, "duplicate_paragraphs": sum(len(p["origins"]) - 1 for p in provenance),
        "excluded_url_paragraphs": excluded,
        "notes": ["Source files were not modified.", "Case-sensitive paragraph deduplication after whitespace normalization; all source occurrences retained in lineage.",
                  "HTTP(S)-bearing paragraphs omitted from this generated training projection; originals and exact source hashes retained.",
                  "Raw language-model corpus, not curated instruction data; source permissions and attribution must be reviewed."]}
    _atomic_text(output_path, corpus)
    _atomic_text(manifest_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=PACKAGE_ROOT)
    parser.add_argument("--output", type=Path, default=PACKAGE_ROOT / "build" / "corpus.txt")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--require-all", action="store_true", help="Reject missing or empty sources before writing artifacts.")
    args = parser.parse_args(argv)
    result = prepare_corpus(args.source_dir, args.output, args.manifest, require_all=args.require_all)
    print(json.dumps({"corpus_file": str(args.output), "characters": result["corpus_characters"],
        "unique_paragraphs": result["unique_paragraphs"], "sources_used": len(result["sources"]),
        "missing_sources": result["missing_sources"], "sha256": result["corpus_sha256"]}, indent=2))
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
