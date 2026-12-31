"""Derive compact noun hypernym/instance-hypernym offsets from pinned WordNet 3.0.

The existing lexicon/LICENSE.txt must accompany this derived index. The source
archive is verified before parsing; no files are extracted. No user material.
"""
from __future__ import annotations
import argparse
from array import array
from collections import defaultdict, deque
import base64
import hashlib
import json
import lzma
import struct
import sys
import tarfile
from pathlib import Path

SOURCE="https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz"
SOURCE_SHA256="640db279c949a88f61f851dd54ebbb22d003f8b90b85267042ef85a3781d3a52"
LICENSE_SHA256="7731175a77952e259390b496fab905e57118b8d19ad3a8383c67eee724ff443f"
DICTIONARY_SHA256="85f1f50ad68a204dbdb1c4e3a554eaaf79a4ea424b3888f337de37893fb34f5f"
MAGIC=b"MWHN1\x00\x00\x00"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def build(archive, output):
    archive=Path(archive);output=Path(output)
    if archive.stat().st_size>16_000_000 or sha(archive.read_bytes())!=SOURCE_SHA256:
        raise ValueError("Not the pinned WordNet 3.0 archive.")
    if output.exists():
        raise FileExistsError(output)
    with tarfile.open(archive,"r:gz") as bundle:
        def member(name,limit):
            info=bundle.getmember("WordNet-3.0/"+name)
            if not info.isfile() or info.size>limit:
                raise ValueError("Unexpected source member.")
            return bundle.extractfile(info).read()
        license_text=member("LICENSE",32_000)
        if sha(license_text)!=LICENSE_SHA256:
            raise ValueError("WordNet license digest differs.")
        nouns=member("dict/data.noun",32_000_000)
    nodes=set();edges=set()
    for line in nouns.decode("ascii").splitlines():
        if not line or not line[0].isdigit():
            continue
        fields=line.split("|",1)[0].split()
        child=int(fields[0]);nodes.add(child)
        position=4+2*int(fields[3],16);count=int(fields[position]);position+=1
        for i in range(count):
            sym,target,pos,scope=fields[position+4*i:position+4*i+4]
            if sym in ("@","@i"):
                if pos!="n" or scope!="0000":
                    raise ValueError("Unexpected lexical or non-noun hypernym.")
                edges.add((child,int(target)))
    if len(nodes)!=82115 or not 80_000<=len(edges)<=100_000:
        raise ValueError(f"Unexpected noun or edge count: {len(nodes)}, {len(edges)}")
    if any(child not in nodes or parent not in nodes or child==parent for child,parent in edges):
        raise ValueError("Invalid hypernym endpoints.")
    # Independently verify the complete graph is acyclic at build time.
    child_count={node:0 for node in nodes}
    descendants=defaultdict(list)
    for child,parent in edges:
        child_count[child]+=1
        descendants[parent].append(child)
    ready=deque(node for node,n in child_count.items() if not n)
    visited=0
    while ready:
        parent=ready.popleft();visited+=1
        for child in descendants[parent]:
            child_count[child]-=1
            if not child_count[child]:
                ready.append(child)
    if visited!=len(nodes):
        raise ValueError("Cycle in WordNet noun taxonomy.")
    ordered=sorted(edges)
    children=array("I",(x[0] for x in ordered));parents=array("I",(x[1] for x in ordered))
    if children.itemsize!=4:
        raise ValueError("Unexpected integer array format.")
    if sys.byteorder=="little":
        children.byteswap();parents.byteswap()
    raw=MAGIC+struct.pack(">I",len(ordered))+children.tobytes()+parents.tobytes()
    compressed=lzma.compress(raw,preset=6)
    manifest={"format":"mochi-wordnet-noun-hypernyms/1","wordnet":"Princeton WordNet 3.0",
        "source":SOURCE,"source_sha256":SOURCE_SHA256,"license_file":"LICENSE.txt",
        "license_sha256":LICENSE_SHA256,"license_notice":license_text.decode("ascii"),"dictionary_sha256":DICTIONARY_SHA256,
        "data_noun_sha256":sha(nouns),"noun_synsets":len(nodes),"edges":len(ordered),
        "raw_bytes":len(raw),"raw_sha256":sha(raw),"compressed_bytes":len(compressed),
        "compressed_sha256":sha(compressed),"payload":base64.b64encode(compressed).decode("ascii")}
    output.write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in manifest.items() if k!="payload"},indent=2))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path);parser.add_argument("output",type=Path)
    args=parser.parse_args();build(args.archive,args.output)
