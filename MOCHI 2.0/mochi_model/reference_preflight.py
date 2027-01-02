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


# Independently pinned extension, not a 46th row in the legacy manifest.
# Keeping PATHS exactly unchanged preserves signed update compatibility.
TAXONOMY_PATH = "mochi_model/lexicon/noun-hypernyms.json"
TAXONOMY_ROW = (270310, "ed6f1799bea12ea1ae34d3ac0b299670f55e59466c6436f941588359610e7212")


def verify_taxonomy(root=ROOT):
    """Check only bounded stored bytes; do not unpack the graph or dictionary."""
    verify_bytes(TAXONOMY_PATH, local_bytes(root, TAXONOMY_PATH, 400_000), TAXONOMY_ROW)
    return TAXONOMY_ROW[0]


# Separate, tightly scoped Academy companion. The legacy 45-row
# manifest remains unchanged so previous signed updaters can install the
# two ordinary JSON assets. The content file has exactly one canonical copy.
FOUNDATIONS_PATH = "mochi_model/academy_data/foundations.json"
FOUNDATIONS_MANIFEST = "mochi_model/academy_data/foundations-manifest.json"
FOUNDATIONS_ROW = (75242, "8ad4e3f5ff9ebef257fc4a9554a3f6eadcadfabfe4ad6175e2766e6402046f47")
FOUNDATIONS_MAX = 120_000
FOUNDATIONS_FILES = frozenset({FOUNDATIONS_PATH, FOUNDATIONS_MANIFEST})
PREFLIGHT_PATH = "mochi_model/reference_preflight.py"


def _foundation_pin(size, digest):
    if (type(size) is not int or not 0 < size <= FOUNDATIONS_MAX
            or not isinstance(digest, str) or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("Invalid foundational Academy companion digest.")
    return size, digest


def parse_foundations_manifest(raw):
    if not 0 < len(raw) <= 1024:
        raise ValueError("Foundational Academy companion manifest exceeds its limit.")
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("Duplicate foundational Academy manifest member.")
            result[k] = v
        return result
    info = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(info, dict)
            or set(info) != {"format", "path", "bytes", "sha256"}
            or info["format"] != "mochi-academy-foundations-manifest/1"
            or info["path"] != FOUNDATIONS_PATH):
        raise ValueError("Invalid foundational Academy companion manifest.")
    return _foundation_pin(info["bytes"], info["sha256"])


def _literal_code_pin(raw, identifier):
    """Read a single literal code pin from signed candidate bytes; never execute code."""
    import ast
    if not 0 < len(raw) <= 100_000:
        raise ValueError("Candidate reference preflight exceeds its limit.")
    try:
        tree = ast.parse(raw.decode("utf-8"))
        assignments = [node for node in tree.body if isinstance(node, ast.Assign)
                       and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                       and node.targets[0].id == identifier]
        stores = [node for node in ast.walk(tree) if isinstance(node, ast.Name)
                  and isinstance(node.ctx, ast.Store) and node.id == identifier]
        if len(assignments) != 1 or len(stores) != 1 or assignments[0].targets[0] is not stores[0]:
            raise ValueError("Candidate reference code pin must be a single literal declaration.")
        value = assignments[0].value
        if not isinstance(value, ast.Tuple) or len(value.elts) != 2 or not all(isinstance(n, ast.Constant) for n in value.elts):
            raise ValueError("Candidate reference code pin is not literal.")
        return tuple(n.value for n in value.elts)
    except (SyntaxError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("Candidate reference preflight is invalid.") from exc


def foundation_code_pin(raw):
    return _foundation_pin(*_literal_code_pin(raw, "FOUNDATIONS_ROW"))


def foundation_local_row(root=ROOT):
    row = parse_foundations_manifest(local_bytes(root, FOUNDATIONS_MANIFEST, 1024))
    if row != FOUNDATIONS_ROW:
        raise ValueError("Foundational Academy manifest differs from the opening code pin.")
    return row


def verify_foundations(root=ROOT):
    """Verify bounded canonical educational data without loading any model."""
    row = foundation_local_row(root)
    verify_bytes(FOUNDATIONS_PATH, local_bytes(root, FOUNDATIONS_PATH, FOUNDATIONS_MAX), row)
    return row[0]


# Independent named-fiction companion; leave the legacy 45-row manifest compatible.
DATA_PACK_PATH = "packs/star-trek-data.zip"
DATA_PACK_ROW = (11304, "2a6672fbe31c65bb1e8fedca505c4ee5e0c1d319ef68a6495f4cd2052e5fdff9")

def verify_data_pack(root=ROOT):
    verify_bytes(DATA_PACK_PATH, local_bytes(root, DATA_PACK_PATH, 100_000), DATA_PACK_ROW)
    return DATA_PACK_ROW[0]


# Independently pinned named cookbook companion; legacy 45-file updater
# manifest remains byte-for-byte compatible with previous releases.
COOKBOOK_PACK_PATH = "packs/world-home-cooking.zip"
COOKBOOK_PREVIOUS_ROW = (13473, "90cbf57eeac0a7b7621cb9beff9189fb8cdf2d45c1f916f26a6d0048b4afb92a")
COOKBOOK_PACK_ROW = (18706, "c6dfee77066758aad692c134c4d5270c47bd00d703bdc02f313a73f54af9298a")

def verify_cookbook_pack(root=ROOT):
    verify_bytes(COOKBOOK_PACK_PATH, local_bytes(root, COOKBOOK_PACK_PATH, 100_000), COOKBOOK_PACK_ROW)
    return COOKBOOK_PACK_ROW[0]


def cookbook_code_pin(raw):
    size, digest = _literal_code_pin(raw, "COOKBOOK_PACK_ROW")
    if (type(size) is not int or not 0 < size <= 100_000
            or not isinstance(digest, str) or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("Invalid cookbook companion digest.")
    return size, digest


PRACTICAL_PACK_PATH = "packs/practical-home-trail.zip"
PRACTICAL_PACK_ROW = (7014, "f8c52c5e56a9baf5381a095c73578375d762432d70a64c9d926ec6a3517386e4")

def verify_practical_pack(root=ROOT):
    verify_bytes(PRACTICAL_PACK_PATH, local_bytes(root, PRACTICAL_PACK_PATH, 100_000), PRACTICAL_PACK_ROW)
    return PRACTICAL_PACK_ROW[0]


def practical_code_pin(raw):
    size, digest = _literal_code_pin(raw, "PRACTICAL_PACK_ROW")
    if (type(size) is not int or not 0 < size <= 100_000
            or not isinstance(digest, str) or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("Invalid practical home and trail companion digest.")
    return size, digest


# Pinned original history/civics companion; legacy inventory remains unchanged.
HISTORY_CIVICS_PATH = "packs/history-civics.zip"
HISTORY_CIVICS_ROW = (39223, "8a17aedb208bb49c385366032c57245995384dc99add9cf6348eaf42c52b2adf")

def verify_history_civics(root=ROOT):
    verify_bytes(HISTORY_CIVICS_PATH, local_bytes(root, HISTORY_CIVICS_PATH, 100_000), HISTORY_CIVICS_ROW)
    return HISTORY_CIVICS_ROW[0]


def history_civics_code_pin(raw):
    size, digest = _literal_code_pin(raw, "HISTORY_CIVICS_ROW")
    if (type(size) is not int or not 0 < size <= 100_000
            or not isinstance(digest, str) or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("Invalid history and civics companion digest.")
    return size, digest


# Pinned compact geographic facts, separate from unchanged foundation cards.
GEOGRAPHY_PATH = "mochi_model/academy_data/geography.json"
GEOGRAPHY_ROW = (12094, 'f26ea3100b76495478558f0e3af33c54df1eb0e77982963a3b1650146a306d34')
GEOGRAPHY_MAX = 24_000

def verify_geography(root=ROOT):
    verify_bytes(GEOGRAPHY_PATH, local_bytes(root, GEOGRAPHY_PATH, GEOGRAPHY_MAX), GEOGRAPHY_ROW)
    return GEOGRAPHY_ROW[0]


def geography_code_pin(raw):
    """A signed older release lacking this feature may omit its pin."""
    import ast
    if not 0 < len(raw) <= 100_000:
        raise ValueError("Candidate reference preflight exceeds its limit.")
    try:
        tree=ast.parse(raw.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("Candidate geography preflight is invalid.") from exc
    stores=[node for node in ast.walk(tree) if isinstance(node,ast.Name)
            and isinstance(node.ctx,ast.Store) and node.id=="GEOGRAPHY_ROW"]
    if not stores:return None
    assignments=[node for node in tree.body if isinstance(node,ast.Assign)
                 and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                 and node.targets[0].id=="GEOGRAPHY_ROW"]
    if len(stores)!=1 or len(assignments)!=1 or assignments[0].targets[0] is not stores[0]:
        raise ValueError("Candidate geography pin must be a single literal declaration.")
    value=assignments[0].value
    if not isinstance(value,ast.Tuple) or len(value.elts)!=2 or not all(isinstance(n,ast.Constant) for n in value.elts):
        raise ValueError("Candidate geography pin is not literal.")
    size,digest=_foundation_pin(*(n.value for n in value.elts))
    if size>GEOGRAPHY_MAX:raise ValueError("Candidate geography is oversized.")
    return size,digest


# Immutable companion archive added without altering the legacy 45-row manifest.
CLASSICS_PATH = "packs/academy-classics.zip"
CLASSICS_ROW = (567502, "8cb57526e3efe0ffe98121ede0ad597c282c6ddb8a579945600cbe2402eea167")
CLASSICS_MEMBERS = frozenset({"catalog.json","gilgamesh.txt.gz","latin-beginners.txt.gz","latin-grammar.txt.gz"})


def verify_classics(root=ROOT):
    verify_bytes(CLASSICS_PATH, local_bytes(root, CLASSICS_PATH), CLASSICS_ROW)
    return CLASSICS_ROW[0]


def classics_code_pin(raw):
    """Read the literal signed/exported classics pin, never execute that file."""
    size, digest = _literal_code_pin(raw, "CLASSICS_ROW")
    if (type(size) is not int or not 0 < size <= MAX_FILE
            or not isinstance(digest, str) or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("Invalid Academy classics companion digest.")
    return size, digest

# Immutable Italian source companion. Keep the legacy reference manifest intact.
ITALIAN_PATH = "packs/academy-italian.zip"
ITALIAN_ROW = (262935, "9cd87a1c9e1d5db07444952a79335c9b20c5cd0ad1a721ab31f834cae07c5117")
ITALIAN_MEMBERS = frozenset({"catalog.json","section-index.json","liberty-it.txt.gz","storia-scienze-it.txt.gz"})


def verify_italian(root=ROOT):
    verify_bytes(ITALIAN_PATH, local_bytes(root, ITALIAN_PATH), ITALIAN_ROW)
    return ITALIAN_ROW[0]


def italian_code_pin(raw):
    """Legacy signed releases predate this optional declaration."""
    import ast
    tree=ast.parse(raw.decode("utf-8"))
    if not any(isinstance(node,ast.Name) and node.id=="ITALIAN_ROW" and isinstance(node.ctx,ast.Store) for node in ast.walk(tree)):
        return None
    size,digest=_literal_code_pin(raw,"ITALIAN_ROW")
    if (type(size) is not int or not 0<size<=MAX_FILE or not isinstance(digest,str)
            or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("Invalid Italian Academy companion pin.")
    return size,digest
