"""Build MOCHI's offline dictionary from the official WordNet 3.0 tar.gz.

No member is extracted to disk; only the pinned archive is accepted. The
compact database keeps English lemmas, ordered senses, glosses, synonyms,
and irregular morphology. The license is copied alongside every distribution.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import sqlite3
import tarfile
import tempfile
from pathlib import Path

SOURCE_URL = "https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz"
SOURCE_SHA256 = "640db279c949a88f61f851dd54ebbb22d003f8b90b85267042ef85a3781d3a52"
PARTS = {"noun": "n", "verb": "v", "adj": "a", "adv": "r"}
# Chunks are distribution units, not separate dictionaries.
CHUNK_SIZE = 480_000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build(archive: Path, output: Path):
    if archive.stat().st_size > 16_000_000 or sha(archive.read_bytes()) != SOURCE_SHA256:
        raise ValueError("Not the pinned Princeton WordNet 3.0 source archive.")
    output.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive, "r:gz") as bundle, tempfile.TemporaryDirectory() as tmp:
        def member(name):
            info = bundle.getmember("WordNet-3.0/" + name)
            if not info.isfile() or info.size > 32_000_000:
                raise ValueError("Unexpected archive member.")
            return bundle.extractfile(info).read()

        license_text = member("LICENSE")
        (output / "LICENSE.txt").write_bytes(license_text)
        db = Path(tmp) / "wordnet.sqlite3"
        con = sqlite3.connect(db)
        try:
            con.executescript("""
                PRAGMA page_size=4096;
                CREATE TABLE sense(pos TEXT, offset INTEGER, gloss TEXT, synonyms TEXT,
                    PRIMARY KEY(pos, offset)) WITHOUT ROWID;
                CREATE TABLE word(lemma TEXT, pos TEXT, rank INTEGER, offset INTEGER,
                    PRIMARY KEY(lemma,pos,rank)) WITHOUT ROWID;
                CREATE TABLE exception(form TEXT, pos TEXT, lemma TEXT,
                    PRIMARY KEY(form,pos,lemma)) WITHOUT ROWID;
            """)
            for name, pos in PARTS.items():
                for line in member("dict/data." + name).decode("ascii").splitlines():
                    if not line or not line[0].isdigit():
                        continue
                    fields, gloss = line.split("|", 1)
                    parts = fields.split()
                    offset = int(parts[0])
                    count = int(parts[3], 16)
                    synonyms = [parts[4 + 2*i].replace("_", " ") for i in range(count)]
                    con.execute("INSERT INTO sense VALUES(?,?,?,?)",
                                (pos, offset, gloss.strip(), json.dumps(synonyms, ensure_ascii=True)))
                for line in member("dict/index." + name).decode("ascii").splitlines():
                    if not line or line[0].isspace():
                        continue
                    fields = line.split()
                    lemma, count = fields[0].replace("_", " "), int(fields[2])
                    offsets = fields[-count:]
                    con.executemany("INSERT INTO word VALUES(?,?,?,?)",
                                    [(lemma, pos, rank, int(off)) for rank, off in enumerate(offsets, 1)])
                for line in member("dict/" + name + ".exc").decode("ascii").splitlines():
                    fields = line.split()
                    if fields:
                        con.executemany("INSERT OR IGNORE INTO exception VALUES(?,?,?)",
                            [(fields[0].replace("_", " "), pos, lemma.replace("_", " ")) for lemma in fields[1:]])
            counts = {name: con.execute(sql).fetchone()[0] for name, sql in {
                "unique_lemmas": "SELECT COUNT(DISTINCT lemma) FROM word",
                "senses": "SELECT COUNT(*) FROM sense",
                "word_sense_pairs": "SELECT COUNT(*) FROM word",
                "irregular_forms": "SELECT COUNT(DISTINCT form) FROM exception",
                "unresolved": "SELECT COUNT(*) FROM word w LEFT JOIN sense s ON w.pos=s.pos AND w.offset=s.offset WHERE s.offset IS NULL"
            }.items()}
            if counts["unresolved"] or counts["senses"] != 117659 or counts["unique_lemmas"] != 147306 or counts["word_sense_pairs"] != 206941:
                raise ValueError(f"Unexpected WordNet record counts: {counts}")
            con.commit()
            con.execute("VACUUM")
        finally:
            con.close()
        raw = db.read_bytes()
        compressed = lzma.compress(raw, preset=6)
        chunks = []
        for i, start in enumerate(range(0, len(compressed), CHUNK_SIZE)):
            name = f"wordnet-{i:02d}.xzpart"
            part = compressed[start:start+CHUNK_SIZE]
            (output / name).write_bytes(part)
            chunks.append({"file": name, "bytes": len(part), "sha256": sha(part)})
        manifest = {"format": "mochi-wordnet-sqlite/1", "version": "Princeton WordNet 3.0",
                    "source": SOURCE_URL, "source_sha256": SOURCE_SHA256,
                    "license_file": "LICENSE.txt", "license_sha256": sha(license_text),
                    "database_sha256": sha(raw), "database_bytes": len(raw),
                    "compressed_sha256": sha(compressed), "compressed_bytes": len(compressed),
                    "counts": counts, "chunks": chunks}
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.archive, args.output)
