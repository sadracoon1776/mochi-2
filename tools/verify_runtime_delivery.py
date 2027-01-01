"""Independently verify a runtime ZIP against the exact intended Git tree.

No extraction, installation, credentials, model calls, or owner data access.
Run from the repository, against its committed source export (not updater).
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import stat
import zipfile
from pathlib import Path

import export_runtime as exporter

PREFIX="MOCHI-export/"
MANIFEST=PREFIX+"EXPORT-MANIFEST.json"
MAX_ENTRIES=4096
MAX_TOTAL=512*1024*1024


def _unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError("Duplicate manifest field: "+key)
        result[key]=value
    return result


def _safe_path(path):
    if (not isinstance(path,str) or not path or "\\" in path or ":" in path or
            path.startswith("/") or any(part in {"",".",".."} for part in path.split("/"))):
        raise ValueError("Unsafe delivery path")
    return path


def _shas(data):
    return hashlib.sha256(data).hexdigest()


def _expected_sources(ref):
    commit=exporter.git("rev-parse","--verify",ref+"^{commit}").decode().strip()
    tree=exporter.git("rev-parse",commit+"^{tree}").decode().strip()
    expected={}
    for item in exporter.git("ls-tree","-r","-z",commit).split(b"\0"):
        if not item:continue
        meta,raw_path=item.split(b"\t",1)
        path=raw_path.decode("utf-8")
        if not exporter.included(path):continue
        mode,kind,sha=meta.decode().split()
        if kind!="blob" or mode not in {"100644","100755"}:
            raise ValueError("Nonregular intended source: "+path)
        raw=exporter.git("cat-file","blob",sha)
        expected[path]=(len(raw),_shas(raw))
    missing=exporter.required_paths()-expected.keys()
    if missing:raise ValueError("Intended tree missing required assets: "+", ".join(sorted(missing)))
    for name in exporter.packs.ORIGINAL_ARCHIVES:
        path=exporter.APP+"packs/"+name
        if path in expected:raise ValueError("Duplicate tracked original archive: "+path)
        raw=exporter.original_book_archive(commit,name)
        expected[path]=(len(raw),_shas(raw))
    return commit,tree,expected


def verify(path,ref="HEAD",source_sha=None,archive_sha=None):
    if not path.is_file() or path.stat().st_size>MAX_TOTAL:
        raise ValueError("Missing or oversized runtime ZIP")
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):digest.update(block)
    actual=digest.hexdigest()
    if archive_sha and actual!=archive_sha:raise ValueError("Runtime delivery SHA-256 differs from receipt")
    commit,tree,expected=_expected_sources(ref)
    published=source_sha or commit
    if not re.fullmatch(r"[a-f0-9]{40}",published):raise ValueError("Expected complete source SHA")
    return _verify_archive(path,expected,published,tree,actual)


def _verify_archive(path,expected,source_commit,tree,archive_sha):
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        if len(entries)>MAX_ENTRIES or sum(i.file_size for i in entries)>MAX_TOTAL:
            raise ValueError("Delivery expansion exceeds verification bounds")
        by_name={}
        for entry in entries:
            if not entry.filename.startswith(PREFIX) or entry.is_dir():
                raise ValueError("Unexpected runtime delivery path")
            name=_safe_path(entry.filename[len(PREFIX):])
            if name in by_name or entry.flag_bits&1 or stat.S_ISLNK(entry.external_attr>>16):
                raise ValueError("Duplicate, encrypted or linked delivery entry: "+name)
            if entry.file_size>exporter.MAX_FILE:raise ValueError("Oversized runtime delivery entry")
            by_name[name]=entry
        manifest=json.loads(z.read(MANIFEST),object_pairs_hook=_unique)
        if (not isinstance(manifest,dict) or manifest.get("format")!="mochi-runtime-source-export/1" or
            manifest.get("source_commit")!=source_commit or manifest.get("git_tree")!=tree or
            manifest.get("contains_owner_data") is not False or manifest.get("signed_update") is not False):
            raise ValueError("Delivery source/format receipt differs from intended release")
        files=manifest.get("files")
        if not isinstance(files,list) or len(files)>MAX_ENTRIES:raise ValueError("Invalid delivery manifest inventory")
        rows={}
        for row in files:
            name=_safe_path(row["path"])
            if name in rows or type(row["bytes"]) is not int or not re.fullmatch(r"[a-f0-9]{64}",row["sha256"]):
                raise ValueError("Invalid or duplicate delivery manifest row")
            rows[name]=(row["bytes"],row["sha256"])
        intended=set(expected)|{"START-HERE.txt"}
        if set(rows)!=intended or set(by_name)!=intended|{"EXPORT-MANIFEST.json"}:
            raise ValueError("Delivery files do not exactly match intended inventory")
        for name,record in rows.items():
            data=z.read(by_name[name])
            observed=(len(data),_shas(data))
            if observed!=record or (name in expected and observed!=expected[name]):
                raise ValueError("Delivery content mismatch: "+name)
            if name=="START-HERE.txt" and (source_commit.encode() not in data or tree.encode() not in data):
                raise ValueError("Start-here receipt does not identify intended source")
    return {"result":"verified","source_commit":source_commit,"git_tree":tree,
            "sha256":archive_sha,"files":len(rows),"source_files_and_originals":len(expected),
            "scope":"Exact committed runtime files, generated pinned originals and delivery manifest; not a signed update or actual installation."}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("--ref",default="HEAD")
    parser.add_argument("--source-sha")
    parser.add_argument("--archive-sha")
    args=parser.parse_args()
    print(json.dumps(verify(args.archive,args.ref,args.source_sha,args.archive_sha),indent=2))
