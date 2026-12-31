"""Local, read-only integrity check for the shipped opening reference package."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "mochi_model/reference-assets.json"
FORMAT = "mochi-reference-assets/1"
# The signed program fixes the permissible paths; a manifest cannot authorize
# arbitrary files, private data, or external downloads.
PACK_IDS = (
    "academy-master", "collective-journey-doctrine", "collective-research-supplement",
    "mochi-academy", "musical-glossary", "paleozoic-diet", "sonic-architecture",
    "universal-musical-language",
)
ACADEMY_NAMES = (
    "catalog.json", "lessons.json", "training_qa.txt", "agent-autonomy.txt",
    "breads-pizza.txt", "emerald-tablets.txt", "fables.txt.gz", "fairy-tales.txt.gz",
    "helpful-stories.txt", "kitchen-guide.txt", "language-reasoning.txt",
    "learning-pipelines.txt", "liberty.txt.gz", "rhetoric.txt.gz", "senses.txt",
    "stews-pantry.txt", "sumerian-texts.txt", "suspense.txt.gz",
)
PATHS = frozenset({
    *(f"packs/{name}.zip" for name in PACK_IDS),
    *(f"mochi_model/academy_data/{name}" for name in ACADEMY_NAMES),
    "mochi_model/lexicon/manifest.json",
    "mochi_model/lexicon/LICENSE.txt",
    *(f"mochi_model/lexicon/wordnet-{i:02d}.xzpart" for i in range(13)),
    "mochi_model/pronunciation/LICENSE",
    "mochi_model/pronunciation/SOURCE.md",
    *(f"mochi_model/pronunciation/cmudict-{i:02d}.xzpart" for i in range(2)),
})
MAX_FILE = 5_000_000


def parse(raw):
    if len(raw) > 32_000:
        raise ValueError("Reference package manifest exceeds its limit.")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise ValueError("Unsupported reference package manifest.")
    rows = manifest.get("files")
    if not isinstance(rows, list) or len(rows) != len(PATHS):
        raise ValueError("Reference package manifest is incomplete.")
    checked = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid reference asset record.")
        name, size, digest = row.get("path"), row.get("bytes"), row.get("sha256")
        if (not isinstance(name, str) or name not in PATHS or name in checked
                or type(size) is not int or not 0 < size <= MAX_FILE
                or not isinstance(digest, str) or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)):
            raise ValueError("Invalid or duplicate reference asset record.")
        checked[name] = (size, digest)
    if set(checked) != PATHS:
        raise ValueError("Reference package manifest is incomplete.")
    return checked


def local_bytes(root, name, limit=MAX_FILE):
    root = Path(root)
    path = root
    for part in name.split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Reference asset must not be a symbolic link: {name}")
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f"Missing or oversized reference asset: {name}")
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"Oversized reference asset: {name}")
    return raw


def verify_bytes(name, raw, row):
    size, digest = row
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Reference asset integrity check failed: {name}")


def verify(root=ROOT):
    """Check without expanding any book, creating caches, or touching owner data."""
    rows = parse(local_bytes(root, MANIFEST, 32_000))
    for name, row in sorted(rows.items()):
        verify_bytes(name, local_bytes(root, name), row)
    return len(rows), sum(size for size, _ in rows.values())


def report(root=ROOT):
    count, size = verify(root)
    print(f"Opening local references verified: {count} files, {size:,} bytes "
          f"({len(PACK_IDS)} knowledge packs, Academy books, English dictionary/pronunciation).")
    return count, size
