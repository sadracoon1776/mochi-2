"""Experimental optional specialist English/Italian machine translation.

Argos 1.0 models are not bundled. An owner may explicitly import an exact
official local archive; this module never downloads, reads Stanza pickles,
calls a provider, or changes the ordinary chat route.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import os
from pathlib import Path
import shutil
import tempfile
from threading import RLock
import zipfile

ROOT=Path(__file__).resolve().parents[1]
PACKAGES={
 "en-it":(87660780,"dde2180001a47904ecbbd688a41e35db8a040e4fd5b52e4f29b4bb499516ab32"),
 "it-en":(87190224,"d2dd23b8b702f612b8127f07c7a0391f5f2a8b93344e6ddc9dd93c81824e85cb"),
}
MEMBERS={
 "en-it":{
  "sentencepiece.model":(801243,"0503fe98ebbe65aeb345e7c55d8d93328cbd8614b263b3f1b61cb8ef8d209452"),
  "model/model.bin":(94392546,"88c5c41ac1ed1deb0ba4e5fe5cc8a926b0b2a760f4e4a2ce0685bba39190b8f0"),
  "model/shared_vocabulary.txt":(307505,"627863c746ba7ca9d78aa0acfdf3ae43c2d658efb426c838b67735ee8695bfa7"),
  "metadata.json":(159,"c87c77d787220c88a881676796073314fd4a0954796677692935d8ebc0359c53"),
  "README.md":(200,"937a96fe05999967556d8e816985af6c503c7d6f5c616f17452a41f670855ede"),
 },
 "it-en":{
  "sentencepiece.model":(800051,"6032ad8188c54cc3fc5fcbc9d889cc23ba14023cd3fb23eb347e602ddddfa824"),
  "model/model.bin":(94392546,"93d3fed055df14bf166cec1db8dca9f7db0fc982f52cec2281a1eb877fc78a05"),
  "model/shared_vocabulary.txt":(306313,"2d5a0a02c50f3981868b2342b41b3c1cafba0baaeab76a27f9bed3b3ff1f6deb"),
  "metadata.json":(159,"696691091c8dad66881828f55b168da5caa9a02496ce69fd2109e06c5c71a039"),
  "README.md":(200,"ae12e23e307a2a15673f8819cd79978eda586c7e2a06b11d35c63c89098a4c6a"),
 },
}
VERSIONS={"ctranslate2":"4.6.0","sentencepiece":"0.2.1"}
_ACTIVE=None
_LOCK=RLock()


def _safe_path(root,relative):
    # Fixed relative names, with no links/junctions even at the data root.
    root=Path(root);path=root
    for part in (root,*root.parents):
        if part.is_symlink() or getattr(part,"is_junction",lambda:False)():
            raise ValueError("Redirected Italian translation model directory.")
    for part in relative.split("/"):
        if part in {"",".",".."}:raise ValueError("Invalid Italian model path.")
        path=path/part
        if path.is_symlink() or getattr(path,"is_junction",lambda:False)():
            raise ValueError("Redirected Italian translation model path.")
    return path


def _verify(path,pin):
    if path.is_symlink() or getattr(path,"is_junction",lambda:False)() or not path.is_file() or path.stat().st_size!=pin[0]:
        raise ValueError("Italian translation asset missing or invalid.")
    h=hashlib.sha256();total=0
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            total+=len(block)
            if total>pin[0]:raise ValueError("Italian translation asset exceeded its bound.")
            h.update(block)
    if (total,h.hexdigest())!=pin:raise ValueError("Italian translation asset integrity check failed.")


def import_model(archive,direction,data):
    """Explicit local import only; retain source/license metadata, no overwrite."""
    if direction not in PACKAGES:raise ValueError("Choose en-it or it-en.")
    archive=Path(archive);_verify(archive,PACKAGES[direction])
    base=_safe_path(data,"translation/argos");base.mkdir(parents=True,exist_ok=True)
    target=_safe_path(base,direction)
    if target.exists():
        for name,pin in MEMBERS[direction].items():_verify(_safe_path(target,name),pin)
        return False
    stage=Path(tempfile.mkdtemp(prefix=".import-",dir=base))
    try:
        with zipfile.ZipFile(archive) as z:
            names=z.namelist()
            if len(names)!=len(set(names)):raise ValueError("Duplicate Italian translation archive member.")
            for name,pin in MEMBERS[direction].items():
                member=direction.replace("-","_")+"/"+name
                info=z.getinfo(member)
                if info.file_size!=pin[0] or info.flag_bits&1:
                    raise ValueError("Invalid Italian translation archive member.")
                dest=_safe_path(stage,name);dest.parent.mkdir(parents=True,exist_ok=True)
                total=0;digest=hashlib.sha256()
                with z.open(info) as f,dest.open("xb") as output:
                    for block in iter(lambda:f.read(1024*1024),b""):
                        total+=len(block)
                        if total>pin[0]:raise ValueError("Italian translation member exceeded bound.")
                        digest.update(block);output.write(block)
                if (total,digest.hexdigest())!=pin:raise ValueError("Italian translation member integrity failed.")
        if target.exists() or target.is_symlink():raise ValueError("Italian translation model already exists; no overwrite.")
        stage.rename(target)
        return True
    finally:
        if stage.exists():shutil.rmtree(stage)


def available(data):
    """Read-only pinned local availability; never import native runtime."""
    result={direction:False for direction in PACKAGES}
    try:
        if any(importlib.metadata.version(name)!=version for name,version in VERSIONS.items()):return result
    except (ImportError,OSError,ValueError,importlib.metadata.PackageNotFoundError):return result
    for direction in PACKAGES:
        try:
            folder=_safe_path(data,"translation/argos/"+direction)
            if {p.name for p in folder.iterdir()}!={"model","sentencepiece.model","metadata.json","README.md"}:continue
            if {p.name for p in _safe_path(folder,"model").iterdir()}!={"model.bin","shared_vocabulary.txt"}:continue
            for name,pin in MEMBERS[direction].items():_verify(_safe_path(folder,name),pin)
            result[direction]=True
        except (OSError,ValueError):pass
    return result


def _load(data,direction):
    global _ACTIVE
    folder=_safe_path(data,"translation/argos/"+direction)
    expected_root={"model","sentencepiece.model","metadata.json","README.md"}
    if {p.name for p in folder.iterdir()}!=expected_root:
        raise ValueError("Unexpected Italian model directory inventory.")
    model=_safe_path(folder,"model")
    if {p.name for p in model.iterdir()}!={"model.bin","shared_vocabulary.txt"}:
        raise ValueError("Unexpected Italian model member inventory.")
    stats=[]
    for name,pin in MEMBERS[direction].items():
        path=_safe_path(folder,name)
        if not path.is_file() or path.stat().st_size!=pin[0]:
            raise ValueError("Italian specialist model is not installed or is incomplete.")
        stamp=path.stat()
        stats.append((str(path),stamp.st_size,stamp.st_mtime_ns,stamp.st_ctime_ns))
    key=(direction,tuple(stats))
    if _ACTIVE is not None and _ACTIVE[0]==key:return _ACTIVE[1:]
    _ACTIVE=None
    for name,pin in MEMBERS[direction].items():_verify(_safe_path(folder,name),pin)
    for name,version in VERSIONS.items():
        if importlib.metadata.version(name)!=version:
            raise ValueError("Italian specialist runtime package version differs from the tested edition.")
    import ctranslate2,sentencepiece
    sp=sentencepiece.SentencePieceProcessor(model_file=str(folder/"sentencepiece.model"))
    tr=ctranslate2.Translator(str(folder/"model"),device="cpu",compute_type="int8",inter_threads=1,intra_threads=1)
    _ACTIVE=(key,sp,tr)
    return sp,tr


def translate(text,source,target,data):
    """Single complete bounded sentence; optional local CPU draft only."""
    if (source,target) not in {("en","it"),("it","en")} or not isinstance(text,str) or not 0<len(text)<=200:
        return None
    if "\n" in text or "\r" in text or any(ord(c)<32 for c in text):return None
    # No uncontrolled sentence segmentation or Stanza dependency.
    import re
    if re.search(r"(?<=[.!?])\s+",text.strip()[:-1]):return None
    try:
        with _LOCK:
            sp,tr=_load(data,source+"-"+target)
            tokens=sp.encode(text,out_type=str)
            if not 0<len(tokens)<=128:return None
            translated=tr.translate_batch([tokens],beam_size=4,max_decoding_length=128)
            hypothesis=translated[0].hypotheses[0]
            if not 0<len(hypothesis)<128:return None
            output=sp.decode(hypothesis).strip()
            return output if 0<len(output)<=800 else None
    except (OSError,ValueError,RuntimeError,ImportError,KeyError,IndexError,TypeError,importlib.metadata.PackageNotFoundError):
        return None


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-model",required=True,type=Path,help="Owner-supplied exact official local Argos archive; no download.")
    parser.add_argument("--direction",required=True,choices=tuple(PACKAGES))
    args=parser.parse_args(argv)
    from .runtime_guard import installation_lease
    try:
        with installation_lease(ROOT):
            changed=import_model(args.import_model,args.direction,ROOT/"data")
        print("Experimental Italian model imported." if changed else "Exact model already installed; no change.")
        print("Use the separate specialist draft control; no ordinary chat or cloud changes.")
        return 0
    except (OSError,ValueError,KeyError,zipfile.BadZipFile):
        print("Italian model import refused. Check the exact archive, close MOCHI, and preserve existing personal files.")
        return 2

if __name__=="__main__":raise SystemExit(main())
