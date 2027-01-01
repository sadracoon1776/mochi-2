"""Verify and reassemble the optional MOCHI context curriculum, no training."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/"learning-materials"/"training-candidates"/"context-expression-v1"
MAX_ARCHIVE=64*1024*1024
PART_BYTES=512*1024


def digest(raw):return hashlib.sha256(raw).hexdigest()


def _object(pairs):
    out={}
    for key,value in pairs:
        if key in out:raise ValueError("Duplicate manifest field")
        out[key]=value
    return out


def _path(name):
    if (not isinstance(name,str) or not name or name.startswith("/") or "\\" in name or ":" in name
            or any(p in {"",".",".."} for p in name.split("/"))):
        raise ValueError("Unsafe archive path")
    return name


def _read(path,limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:
        raise ValueError("Missing, redirected or oversized curriculum asset")
    with path.open("rb") as file:
        raw=file.read(limit+1)
    if len(raw)>limit:raise ValueError("Curriculum asset exceeds limit")
    return raw


def reassemble(root,output):
    root=Path(root);output=Path(output)
    if output.exists() or output.is_symlink():raise FileExistsError(output)
    manifest=json.loads(_read(root/"manifest.json",256_000),object_pairs_hook=_object)
    if (manifest.get("format")!="mochi-optional-training-curriculum/1"
            or manifest.get("status")!="candidate_material_only"
            or manifest.get("training_performed") is not False or manifest.get("runtime_bundled") is not False):
        raise ValueError("Invalid optional candidate manifest")
    size=manifest.get("archive_bytes")
    if type(size) is not int or not 0<size<=MAX_ARCHIVE:
        raise ValueError("Invalid curriculum archive size")
    parts=manifest["parts"]
    if len(parts)!=(size+PART_BYTES-1)//PART_BYTES:
        raise ValueError("Incorrect curriculum part count")
    rows={}
    for record in manifest["entries"]:
        name=_path(record["path"])
        if name in rows:raise ValueError("Duplicate curriculum manifest entry")
        rows[name]=(record["bytes"],record["sha256"])
    output.parent.mkdir(parents=True,exist_ok=True)
    temp=output.with_name(output.name+".partial")
    if temp.exists() or temp.is_symlink():raise FileExistsError(temp)
    try:
        with temp.open("xb") as stream:
            checksum=hashlib.sha256()
            total=0
            for i,row in enumerate(parts):
                name=f"curriculum-{i:03d}.zip.part"
                raw=_read(root/name,PART_BYTES)
                if row["path"]!=name or (len(raw),digest(raw))!=(row["bytes"],row["sha256"]) or len(raw)!=min(PART_BYTES,size-total):
                    raise ValueError("Curriculum part integrity mismatch: "+name)
                stream.write(raw);checksum.update(raw);total+=len(raw)
        if total!=size or checksum.hexdigest()!=manifest["archive_sha256"]:
            raise ValueError("Curriculum archive integrity mismatch")
        with zipfile.ZipFile(temp) as archive:
            infos=archive.infolist()
            if len(infos)!=len(rows) or set(archive.namelist())!=set(rows):
                raise ValueError("Curriculum member inventory mismatch")
            if sum(info.file_size for info in infos)>MAX_ARCHIVE:
                raise ValueError("Curriculum expansion exceeds bounds")
            for info in infos:
                if info.is_dir() or info.flag_bits&1 or info.file_size>MAX_ARCHIVE:
                    raise ValueError("Unexpected curriculum archive member")
                raw=archive.read(info)
                if (len(raw),digest(raw))!=rows[info.filename]:
                    raise ValueError("Curriculum member integrity mismatch")
        # Publish only the verified file, atomically and without overwriting
        # a concurrent owner file. Both paths are in the same directory.
        os.link(temp,output)
        return {"status":"verified","archive_sha256":manifest["archive_sha256"],"bytes":size,
                "parts":len(parts),"entries":len(rows),"training_performed":False}
    finally:
        if temp.exists():temp.unlink()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    print(json.dumps(reassemble(ROOT,args.output),indent=2))
