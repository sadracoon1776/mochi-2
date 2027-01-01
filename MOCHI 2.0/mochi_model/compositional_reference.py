"""Explicit owner-local reading of the optional private compositional fact deck.

The full dataset is never imported into memory, expanded to disk, or injected
into model context. An exact pinned ZIP is read only on named requests.
"""
from __future__ import annotations
import hashlib
import io
import json
import re
import stat
import zipfile
from pathlib import Path
from . import packs

ARCHIVE = "MOCHI-private-compositional-facts-50000.zip"
# This is the exact privately curated deck; arbitrary uploads do not get
# reference authority. A new edition needs a new explicit pinned review.
ARCHIVE_BYTES = 4_746_189
ARCHIVE_SHA256 = "320b9d54c6c12205bb90e817f2eaea00d93044bc105f85815fa3b24ef3124528"
MEMBER = "facts-50000.jsonl"
RECORDS = 50_000
FAMILIES = {
    "arithmetic": 5000, "calendar": 4000, "computing": 1900,
    "food_math": 2000, "fractions": 4500, "geography": 2000,
    "geometry": 4500, "linguistics": 4500, "logic": 4000,
    "music_math": 1500, "science": 3000, "stable_source": 100,
    "statistics": 4500, "taxonomy": 4000, "units": 4500,
}
KINDS = {
    "synthetic_formal": "Formal example with synthetic premises, not an actual event or personal fact.",
    "edition_specific_lexical": "Lexical relationship for named WordNet 3.0 noun senses, not current independent factual verification.",
    "source_grounded_stable": "Restatement of a reviewed educational source; not independent empirical verification.",
}
MAX_LINE = 4_096
MAX_MEMBER = 24_000_000
DIRECT = re.compile(r"(?:compositional fact|fact record)\s*:\s*(MCF[0-9]{5})", re.I)
STUDY = re.compile(r"study compositional facts\s*:\s*([a-z][a-z _]{0,24}?)(?:\s+([0-9]{1,5}))?", re.I)


def _demand(prompt):
    if not isinstance(prompt, str) or len(prompt)>100:
        return None
    text = prompt.strip().rstrip("?! .")
    if text.casefold() in {"compositional facts", "study compositional facts"}:
        return ("catalog",)
    if match := DIRECT.fullmatch(text):
        return ("record", int(match[1][3:]))
    if match := STUDY.fullmatch(text):
        family = "_".join(match[1].lower().split())
        return ("family", family, int(match[2] or 1))
    return None


def _archive_path(application):
    return Path(application.runtime.registry_path).parent / "private_sources" / ARCHIVE


def _read_snapshot(path):
    # Refuse linked directories and files. Read a small immutable snapshot,
    # hash its bytes before parsing, and never cache the archive or records.
    for part in (path.parent, path):
        st = part.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
            raise ValueError("Linked private reference refused")
    if not stat.S_ISDIR(path.parent.lstat().st_mode) or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Nonregular private reference refused")
    if path.stat().st_size != ARCHIVE_BYTES:
        raise ValueError("Wrong private reference size")
    with path.open("rb") as inp:
        raw=inp.read(ARCHIVE_BYTES+1)
    if len(raw)!=ARCHIVE_BYTES or hashlib.sha256(raw).hexdigest()!=ARCHIVE_SHA256:
        raise ValueError("Wrong private reference digest")
    return raw


def _record(raw, demand):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        info=archive.getinfo(MEMBER)
        if info.file_size>MAX_MEMBER or info.flag_bits&1:
            raise ValueError("Invalid private reference member")
        count=0
        family_marker=(f'"family":"{demand[1]}"'.encode("ascii") if demand[0]=="family" else None)
        with archive.open(info) as stream:
            for index in range(1, RECORDS+1):
                line=stream.readline(MAX_LINE+1)
                if not 0<len(line)<=MAX_LINE or not line.endswith(b"\n"):
                    raise ValueError("Invalid private reference row")
                # Exact record IDs are sequential in the verified archive;
                # skip JSON decode for all earlier rows when seeking by ID.
                if demand[0]=="record" and index!=demand[1]:
                    continue
                # The canonical deck was byte-pinned; skip decoding unrelated
                # rows by checking its canonical JSON family marker first.
                if family_marker is not None and family_marker not in line:
                    continue
                row=json.loads(line)
                if row.get("id")!=f"MCF{index:05d}" or row.get("split")!="training_only":
                    raise ValueError("Wrong private reference row identity")
                if demand[0]=="family":
                    if row.get("family")!=demand[1]:
                        continue
                    count+=1
                    if count!=demand[2]:
                        continue
                return row
    raise ValueError("Record not present")


def handle(application, agent_id, prompt):
    demand=_demand(prompt)
    if demand is None:
        return None
    from . import collective
    if not collective.local_owner(application, agent_id):
        return packs.PrivateReference("This private learning source is available only to the authorized local owner.")
    if demand[0]=="record" and not 1<=demand[1]<=RECORDS:
        return packs.PrivateReference("Record numbers range from MCF00001 to MCF50000.",source_text="No verified fact record was read for this request.")
    if demand[0]=="family" and (demand[1] not in FAMILIES or not 1<=demand[2]<=FAMILIES[demand[1]]):
        return packs.PrivateReference("No such subject or record number. Ask: Compositional facts.",source_text="No verified fact record was read for this request.")
    try:
        raw=_read_snapshot(_archive_path(application))
        if demand[0]=="catalog":
            listing=", ".join(f"{k.replace('_',' ')} ({v:,})" for k,v in FAMILIES.items())
            text=(f"Private compositional reference: {RECORDS:,} records across {len(FAMILIES)} subjects. "
                  "This is a read-only educational reference, not learned model weights or memories. "
                  f"Subjects: {listing}. "
                  "Try 'Compositional fact: MCF00001' or 'Study compositional facts: food math 1'.")
            return packs.PrivateReference(text,display_text=text,source_text="Exact private deck, verified by its pinned SHA-256; no automatic memory writes.")
        row=_record(raw,demand)
        fact=row.get("fact");kind=KINDS[row["kind"]];ids=row["source_ids"];derivation=row["derivation"]
        if (not isinstance(fact,str) or not 0<len(fact)<=1000 or not isinstance(derivation,str)
                or not 0<len(derivation)<=400 or not isinstance(ids,list) or not 1<=len(ids)<=12
                or any(not isinstance(i,str) or len(i)>100 for i in ids)
                or any(re.search(r"https?://",s,re.I) for s in (fact,derivation,*ids))):
            raise ValueError("Invalid private reference fields")
        # Keep the source classification explicit in each visible response.
        text=f"{fact}\n\n{kind}"
        source=(f"Private compositional fact {row['id']}; subject {row['family']}; "
                f"rule {row['rule']}; source references: {', '.join(ids)}. "
                f"{kind} Derivation: {derivation}")
        return packs.PrivateReference(text,display_text=text,source_text=source)
    except FileNotFoundError:
        return packs.PrivateReference(f"The optional private compositional source is not installed. Place the exact verified archive {ARCHIVE} under the local data/private_sources directory. Nothing has been downloaded or saved.",source_text="No verified fact record was read for this request.")
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,zipfile.BadZipFile,UnicodeError):
        return packs.PrivateReference("I couldn't verify that private compositional source. I won't use it or substitute another edition. Nothing was saved.",source_text="No verified fact record was read for this request.")
