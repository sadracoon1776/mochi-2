"""Explicit, offline Unicode cuneiform sign reference.

This is a script lookup, not a Sumerian language decoder. Only exact supplied
canonical sign identities and readings from the pinned CC0 Oracc projection
are returned. No query history, provider calls, or writes.
"""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import unicodedata
import zlib

SOURCE = "https://github.com/oracc/osl/blob/6eab9ceaa0a4e779033806517262e990094949d9/00lib/osl.asl"
ASL_SHA = "f5cf7a66d381e683e25615c5bb65145870d9d5293dd4d671681d5561cba6c53b"
PACK_SHA = "84d18a5ffc145cdb7c99060ae8f19379080debf3e942db1f07ad5a026282a902"
RAW_SHA = "c74ea009549ea4fbd705bc9b2381a9609fc876decb3bb32b0bbbef1355a6eeab"
PACK_BYTES, RAW_BYTES = 48630, 202319
DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
READING = re.compile(r"[a-zŋšḫṣṭʾ]+[₀₁₂₃₄₅₆₇₈₉]*")

def _read_pack(path):
    with path.open("rb") as f:
        blob = f.read(PACK_BYTES + 1)
    if len(blob) != PACK_BYTES or hashlib.sha256(blob).hexdigest() != PACK_SHA:
        raise ValueError("Sign list integrity failed")
    stream=zlib.decompressobj()
    raw=stream.decompress(blob,RAW_BYTES+1)
    if len(raw)!=RAW_BYTES or not stream.eof or stream.unused_data or stream.unconsumed_tail or hashlib.sha256(raw).hexdigest()!=RAW_SHA:
        raise ValueError("Sign list projection invalid")
    return json.loads(raw)

@lru_cache(maxsize=1)
def _indexes():
    pack=_read_pack(Path(__file__).with_name("palette.json.zlib"))
    if pack["source"]!=SOURCE or pack["sha256"]!=ASL_SHA or pack["license"]!="CC0" or len(pack["entries"])!=1437:
        raise ValueError("Sign list metadata invalid")
    exact=defaultdict(list)
    readings=defaultdict(list)
    for row in pack["entries"]:
        # immutable row; callers get new values.
        item=(row["id"],row["name"],row["glyph"],row["unicode"],tuple(row["readings"]))
        for key in item[:3]: exact[key].append(item)
        for key in item[4]: readings[key].append(item)
    return {k:tuple(v) for k,v in exact.items()}, {k:tuple(v) for k,v in readings.items()}

def lookup(query):
    if not isinstance(query,str) or not query.strip() or len(query)>64:
        return {"status":"invalid_query","matches":[]}
    q=unicodedata.normalize("NFC",query.strip())
    exact,readings=_indexes()
    found=exact.get(q) or readings.get(q)
    route="exact"
    if not found:
        alternate=q.translate(DIGITS)
        if READING.fullmatch(alternate):
            found=readings.get(alternate)
            if found:route="ascii_subscript"
        if not found and READING.fullmatch(alternate) and "h" in alternate:
            found=readings.get(alternate.replace("h","ḫ"))
            if found:route="ascii_h"
    if not found:
        return {"status":"not_found","matches":[],"source":SOURCE}
    return {"status":"sign_reference","match_route":route,"source":SOURCE,"license":"CC0",
            "matches":[dict(id=i[0],name=i[1],glyph=i[2],unicode=i[3],readings=list(i[4])) for i in found]}

FONT_BYTES = 433748
FONT_SHA = "ac997e70013545b311a1703eacd3d8dea080b7b9e17924a69391a6f568b9c023"


@lru_cache(maxsize=1)
def font_bytes():
    """Serve only the exact bundled, licensed font, on explicit demand."""
    with Path(__file__).with_name("NotoSansCuneiform-Regular.otf").open("rb") as f:
        blob = f.read(FONT_BYTES + 1)
    if len(blob) != FONT_BYTES or hashlib.sha256(blob).hexdigest() != FONT_SHA:
        raise ValueError("Cuneiform font integrity failed")
    return blob
