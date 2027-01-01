"""Files you add, kept as plain text in the data folder, so MOCHI can answer from them."""
import io
import hashlib
import functools
import json
import stat
import math
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MAX_FILE_BYTES = 5_000_000
MAX_TEXT = 400_000
PART = 600  # characters in one passage
COMMON = set("about after also and any are because been but can could does for from had has have "
             "her here him his how into its just like more most much not now off one only our out "
             "over said say says she should some such tell than that the their them then there these "
             "they this those very was way well were what when where which who why will with would "
             "you your document documents file summarize summary please give explain say again "
             "detail example another something anything thing "
             "whom whose therefore thus hence however nevertheless otherwise whereas although "
             "furthermore moreover thereby meanwhile yours ours theirs hers".split())
# Lexical ranking only. Original message, labels, punctuation, quoted
# phrase and proof evidence are never rewritten with this token view.
_WORD_TOKEN = re.compile(r"[a-z0-9']{3,}")
_QUOTED_LOOKUP = re.compile('(?:"([^"\\r\\n]{1,180})"|“([^”\\r\\n]{1,180})”|‘([^’\\r\\n]{1,180})’|\'([^\'\\r\\n]{1,180})\')')


def folder(application):
    return Path(application.runtime.registry_path).parent / "documents"


def saved(application):
    try:
        root=folder(application)
        if root.is_symlink():
            return []
        return sorted((p for p in root.glob("*.txt")
                       if p.is_file() and not p.is_symlink() and p.stat().st_size <= MAX_TEXT * 5),
                      key=lambda p: p.stat().st_mtime)
    except OSError:
        return []


def _title(path):
    return path.name[:-4]


def _extract(name, raw):
    kind = Path(name).suffix.lower()
    if kind in (".txt", ".md", ".csv", ".log"):
        return raw.decode("utf-8-sig", errors="replace")
    if kind in (".html", ".htm"):
        return _html_projection(raw)[0]
    if kind == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
                if bundle.getinfo("word/document.xml").file_size > 4 * MAX_FILE_BYTES:
                    raise ValueError("That Word file is too big.")
                root = ElementTree.fromstring(bundle.read("word/document.xml"))
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
            raise ValueError("I couldn't read that Word file.")
        tag = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return "\n".join("".join(t.text or "" for t in p.iter(tag + "t")) for p in root.iter(tag + "p"))
    if kind == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ValueError("Reading PDFs needs one add-on. Type: set up pdf")
        try:
            return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(raw)).pages[:300])
        except Exception:
            raise ValueError("I couldn't read that PDF.")
    raise ValueError("I can read .txt, .md, .csv, .log, .html, .htm, .docx and .pdf files.")


_HTML_FORMAT="mochi-local-html-source/1"
_MAX_HTML_RECORDS=1000
_HTTP_ADDRESS=re.compile(r"https?://[^\s<>\"']*",re.I)

def _without_addresses(text):
    # Preserve visible anchor labels and prose. URLs are opaque pointers,
    # never learning content, and raw originals retain the exact address.
    def omit(m):
        trailing=re.search(r"[.,;:!?)]*$",m[0])[0]
        return trailing
    return "\n".join(line.strip() for line in _HTTP_ADDRESS.sub(omit,text).splitlines()
                     if any(c.isalnum() for c in line)).strip()


def _html_projection(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding="utf-16"
    elif raw.startswith(b"\xef\xbb\xbf"):
        encoding="utf-8-sig"
    else:
        encoding="utf-8"
        declared=re.search(rb"<meta\b[^>]{0,400}\bcharset\s*=\s*[\"']?([a-zA-Z0-9_-]{1,30})",raw[:4096],re.I)
        if declared:
            declared=declared[1].decode("ascii").casefold()
            allowed={"utf-8":"utf-8","utf8":"utf-8","windows-1252":"cp1252","cp1252":"cp1252",
                     "iso-8859-1":"latin-1","latin1":"latin-1","us-ascii":"ascii"}
            if declared not in allowed:
                raise ValueError("Unsupported declared HTML encoding. Save the original as UTF-8 or UTF-16 with a BOM.")
            encoding=allowed[declared]
    try:
        decoded=raw.decode(encoding,errors="strict")
    except UnicodeError as exc:
        raise ValueError("The HTML encoding is invalid or undeclared. Save it as UTF-8.") from exc
    if "\x00" in decoded:
        raise ValueError("That HTML contains binary null characters.")
    from mochi.ingestion import extract_html_document
    body,title=extract_html_document(decoded)
    title=_without_addresses(title)[:120]
    text=_without_addresses(body)
    return text,title,encoding


def _html_root(application):
    return folder(application)/".html-originals"


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _ordinary_stamp(path):
    st=path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,"st_file_attributes",0)&0x400):
        raise ValueError("Unsafe local document file.")
    return st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_ino,st.st_dev


def _bounded_file(path,limit):
    st=_ordinary_stamp(path)
    if st[0]>limit:
        raise ValueError("Local document exceeds its size bound.")
    with path.open("rb") as f:
        raw=f.read(limit+1)
    if len(raw)!=st[0] or _ordinary_stamp(path)!=st:
        raise ValueError("The local document changed while being read.")
    return raw


@functools.lru_cache(maxsize=64)
def _check_original(path,stamp,expected):
    if stamp[0]>MAX_FILE_BYTES or _ordinary_stamp(path)!=stamp:
        raise ValueError("Original HTML source changed.")
    if _digest(_bounded_file(path,MAX_FILE_BYTES))!=expected:
        raise ValueError("Original HTML source checksum mismatch.")
    return True


def _html_records(application):
    root=_html_root(application)
    if root.parent.is_symlink() or root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("Unsafe HTML source store.")
    if not root.exists():return []
    from mochi.core import read_json
    paths=list(root.glob("*.json"))
    if len(paths)>_MAX_HTML_RECORDS:
        raise ValueError("The HTML source index exceeds its local bound.")
    rows=[]
    for path in paths:
        stamp=_ordinary_stamp(path)
        if stamp[0]>8192:raise ValueError("Invalid HTML source record.")
        row=read_json(path,None)
        if (_ordinary_stamp(path)!=stamp or not isinstance(row,dict) or row.get("format")!=_HTML_FORMAT
                or not re.fullmatch(r"[a-f0-9]{64}",str(row.get("sha256",""))) or path.stem!=row["sha256"]
                or type(row.get("bytes")) is not int or not 0<row["bytes"]<=MAX_FILE_BYTES
                or not isinstance(row.get("projection"),str) or Path(row["projection"]).name!=row["projection"]
                or not re.fullmatch(r"[\w .()\[\]-]{1,100}\.txt",row["projection"]) or not re.fullmatch(r"[a-f0-9]{64}",str(row.get("projection_sha256","")))
                or type(row.get("projection_bytes")) is not int or not 0<row["projection_bytes"]<=MAX_TEXT*5
                or not isinstance(row.get("source_name"),str) or not re.fullmatch(r"[\w .()-]{1,80}",row["source_name"])
                or not isinstance(row.get("title"),str) or len(row["title"])>120 or "\n" in row["title"] or _HTTP_ADDRESS.search(row["title"])
                or row.get("encoding") not in {"utf-8","utf-8-sig","utf-16","cp1252","latin-1","ascii"}
                or type(row.get("active")) is not bool or type(row.get("truncated")) is not bool):
            raise ValueError("Invalid or changed HTML source record.")
        rows.append(row)
    return rows


def _verify_html_original(application,row):
    path=_html_root(application)/(row["sha256"]+".source")
    stamp=_ordinary_stamp(path)
    if stamp[0]!=row["bytes"] or not _check_original(path,stamp,row["sha256"]):
        raise ValueError("Original HTML source checksum mismatch.")


def _projection_text(application,path,rows=None):
    # Legacy text/source files remain available as unverified references.
    # Newly managed HTML projections must match their original digest(s).
    if rows is None:
        rows=_html_records(application)
    linked=[r for r in rows if r["projection"]==path.name]
    if linked:
        if not any(r["active"] for r in linked):
            raise ValueError("This HTML document was removed from active reading.")
        active=[r for r in linked if r["active"]]
        data=_bounded_file(path,MAX_TEXT*5)
        digest=_digest(data)
        for row in active:
            if len(data)!=row["projection_bytes"] or digest!=row["projection_sha256"]:
                raise ValueError("HTML reading projection checksum mismatch.")
            _verify_html_original(application,row)
        return data.decode("utf-8")
    return _bounded_file(path,MAX_TEXT*5).decode("utf-8")


def _add_html(application,name,raw):
    from .collective import local_owner
    if not local_owner(application,"mochi-local"):
        raise ValueError("HTML storage requires an authorized local owner import; strict consent cannot be bypassed.")
    digest=_digest(raw)
    from mochi.core import atomic_write_lease,atomic_binary_write,atomic_json_write
    directory=folder(application)
    if directory.is_symlink():
        raise ValueError("Unsafe document folder.")
    with atomic_write_lease(directory):
        originals=_html_root(application)
        if originals.is_symlink():raise ValueError("Unsafe HTML source store.")
        originals.mkdir(mode=0o700,exist_ok=True)
        records=_html_records(application)
        existing=next((r for r in records if r["sha256"]==digest),None)
        source_path=originals/(digest+".source")
        index_path=originals/(digest+".json")
        if existing is not None:
            _verify_html_original(application,existing)
            path=directory/existing["projection"]
            if (path.exists() or path.is_symlink()) and existing["active"]:
                # Exact raw identity plus verified original and projection is
                # sufficient. Do not parse the same large HTML a second time.
                _projection_text(application,path,records)
                return f"I already have this exact original as {_title(path)}. Nothing was rewritten."
        text,title,encoding=_html_projection(raw)
        if not text:
            raise ValueError("I found no readable non-link text in that HTML.")
        projection=text[:MAX_TEXT].encode("utf-8")
        projected_digest=_digest(projection)
        if existing is not None:
            if existing["projection_sha256"]!=projected_digest or existing["projection_bytes"]!=len(projection):
                raise ValueError("Original source projection no longer matches. I won't overwrite the existing reference.")
            if path.exists() or path.is_symlink():
                if _digest(_bounded_file(path,MAX_TEXT*5))!=projected_digest:
                    raise ValueError("Existing HTML reading projection was modified; nothing was overwritten.")
            # A deliberate re-import can restore a previously removed or
            # interrupted projection; never recreate it silently on lookup.
            if not path.exists():
                atomic_binary_write(path,lambda f:f.write(projection))
            existing["active"]=True
            atomic_json_write(index_path,existing)
            application.clear_session_references("documents")
            return f"I restored {_title(path)} from the verified original. Nothing was learned."
        if len(records)>=_MAX_HTML_RECORDS:
            raise ValueError("The HTML source index is full; remove or archive sources before adding more.")
        # Separate original sources with identical complete extracted text
        # retain distinct raw hashes, but share a single active projection.
        shared=None
        if len(text)<=MAX_TEXT:
            for row in records:
                if row["active"] and not row["truncated"] and row["projection_sha256"]==projected_digest:
                    candidate=directory/row["projection"]
                    try:
                        if _projection_text(application,candidate,records).encode("utf-8")==projection:
                            shared=candidate;break
                    except (OSError,ValueError,UnicodeError):
                        continue
        path=shared or directory/f"{name}.txt"
        revised=False
        if shared is None and (path.exists() or path.is_symlink() or any(r["projection"]==path.name for r in records)):
            revised=True
            stem=Path(name)
            path=directory/f"{stem.stem[:50]} [{digest[:12]}]{stem.suffix}.txt"
            if path.exists() or path.is_symlink() or any(r["projection"]==path.name for r in records):
                raise ValueError("A distinct revision path already exists; nothing was overwritten.")
        # Original first, metadata second, active projection last. An
        # interrupted write can be retried from its inert verified original.
        if source_path.exists() or source_path.is_symlink():
            if _digest(_bounded_file(source_path,MAX_FILE_BYTES))!=digest:
                raise ValueError("Existing raw HTML differs from its original checksum.")
        else:
            atomic_binary_write(source_path,lambda f:f.write(raw))
        row={"format":_HTML_FORMAT,"sha256":digest,"bytes":len(raw),"source_name":name,
             "title":title,"encoding":encoding,"projection":path.name,"projection_sha256":projected_digest,
             "projection_bytes":len(projection),"truncated":len(text)>MAX_TEXT,"active":True}
        atomic_json_write(index_path,row)
        if shared is None:
            atomic_binary_write(path,lambda f:f.write(projection))
        application.clear_session_references("documents")
        if shared:
            return f"I kept this distinct original HTML source. Its readable text matches {_title(path)}, so I reused that projection. No new fact was learned."
        note=(" A different original with the same filename was preserved; this is a separate version, not an automatic correction." if revised else "")
        note+=(" Only the first readable part fit; the exact original is retained." if row["truncated"] else "")
        return f"I added {name}.{note} The exact original is stored locally as untrusted source data. Ask me about it, or type 'documents' to see its number. Use Document source NUMBER for provenance; Analyze document NUMBER: question for explicit reasoning."


def add(application, name, raw):
    name = re.sub(r"[^\w .()-]", "_", str(name).replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[-80:]
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError("The file must be under 5 MB and not empty.")
    if Path(name).suffix.lower() in {".html",".htm"}:
        return _add_html(application,name,raw)
    text = _extract(name, raw).strip()
    if not text:
        raise ValueError("I found no text in that file. Scanned pictures of pages don't work.")
    original = text[:MAX_TEXT]
    destination = folder(application) / f"{name}.txt"
    # Compare complete extracted content before writing. A truncated prefix
    # cannot establish that two differently named sources are duplicates.
    def match_existing():
        for existing in [destination] + ([p for p in saved(application) if p != destination]
                                          if len(text) <= MAX_TEXT else []):
            try:
                if (existing.is_symlink() or not existing.is_file()
                        or existing.stat().st_size > MAX_TEXT * 5):
                    continue
                if existing.read_text(encoding="utf-8") == original:
                    note = " Only the first part fit; I did not compare the remainder." if len(text) > MAX_TEXT else ""
                    return f"I already have this document as {_title(existing)}. Nothing was rewritten.{note}"
            except (OSError, UnicodeError):
                continue
        return None
    from mochi.core import atomic_text_write
    duplicate = atomic_text_write(destination, lambda handle: handle.write(original), before=match_existing)
    if duplicate is not None:
        return duplicate
    application.clear_session_references("documents")
    note = " Only the first part fit." if len(text) > MAX_TEXT else ""
    return f"I added {name}.{note} Ask me about it, or type 'documents' to see its number. For explicit reasoning, use Analyze document NUMBER: question."


def _parts(text):
    parts, current = [], ""
    for line in text.splitlines():
        line = " ".join(line.split())
        while line:
            room = PART - len(current) - 1
            if len(line) <= room:
                current, line = f"{current} {line}".strip(), ""
            elif current:
                parts.append(current)
                current = ""
            else:
                cut = line.rfind(" ", 0, PART) if " " in line[:PART] else PART
                parts.append(line[:cut])
                line = line[cut:].strip()
    return parts + ([current] if current else [])


def _words(text):
    return {w.rstrip("s") for w in _WORD_TOKEN.findall(text.lower()) if w not in COMMON}


def _matched_words(text,wanted):
    """Exact projection of the ranking vocabulary onto this query only.

    If a short query term cannot occur even as a substring of the source
    body, none of its original lexical tokens can match (the existing
    suffix removal only removes trailing s). Never apply the prefilter
    to original phrase, entity, authority or evidence checks.
    """
    if not wanted:
        return set()
    lower=text.lower()
    if len(wanted)<=8 and not any(w in lower for w in wanted):
        return set()
    return {stem for raw in _WORD_TOKEN.findall(lower) if raw not in COMMON
            and (stem:=raw.rstrip("s")) in wanted}


def _literal_lookup(message):
    """An entire paired quoted term/title is an exact lookup, not bag-of-words."""
    match=_QUOTED_LOOKUP.fullmatch(message.strip())
    return next((p for p in match.groups() if p is not None),None) if match else None


def _literal_key(text):
    # Normalize spacing and case only. Keep negation, conjunction,
    # punctuation, and whole quoted title/phrase identity intact.
    return " ".join(text.casefold().split())

def _literal_contains(part,key):
    """Match a quoted span without treating a substring as a whole word."""
    value=_literal_key(part)
    start=0
    while (index:=value.find(key,start))>=0:
        end=index+len(key)
        if ((not key[0].isalnum() or index==0 or not value[index-1].isalnum()) and
                (not key[-1].isalnum() or end==len(value) or not value[end].isalnum())):
            return True
        start=index+1
    return False



def _current_cached_passages(application, entries):
    """Existing cached passage revalidation, extended to exact HTML sources."""
    if not entries:
        return []
    wanted={title for title,_ in entries}
    current={}
    try:
        records=_html_records(application)
        competing=set().union(*_competing_projections(records))
    except (OSError,ValueError,UnicodeError):
        # Do not re-use managed HTML projections when provenance is unreadable;
        # unaffected legacy plain-text sources can still be checked.
        records=None
        competing=set()
    for path in saved(application):
        title=_title(path)
        if title not in wanted or path.name in competing:
            continue
        if records is None and path.name.lower().endswith((".html.txt",".htm.txt")):
            continue
        try:
            current[title]=set(_parts(_projection_text(application,path,records or [])))
        except (OSError,ValueError,UnicodeError):
            continue
    return [(title,part) for title,part in entries if part in current.get(title,())]


def follow(application, agent_id, message, *, session_id=None):
    """Keep subjectless follow-ups only within their validated conversation."""
    from .collective import local_owner
    if not local_owner(application,agent_id):
        return []
    found = passages(application, message)
    context = application.session_references(agent_id, session_id)
    if context is None:
        return found
    if found:
        context["documents"] = found
    elif _words(message) or _literal_lookup(message) is not None:  # a new subject, so the old passages no longer apply
        context.pop("documents", None)
    elif "documents" in context:
        valid=_current_cached_passages(application,context["documents"])
        if valid:
            context["documents"]=valid
        else:
            context.pop("documents",None)
    return context.get("documents", [])



def _competing_projections(records):
    by_name={}
    for row in records:
        if row["active"]:
            by_name.setdefault(row["source_name"].casefold(),set()).add(row["projection"])
    return [group for group in by_name.values() if len(group)>1]


def version_conflict(application,message):
    """Don't let implicit retrieval pick one source revision as current truth."""
    if not _html_root(application).exists():
        return None
    wanted=_words(message)
    if not wanted:
        return None
    try:
        records=_html_records(application)
        files=saved(application)
        for group in _competing_projections(records):
            matches=[]
            for n,path in enumerate(files,1):
                if path.name not in group:
                    continue
                try:
                    text=_projection_text(application,path,records)
                except (OSError,ValueError,UnicodeError):
                    continue
                if _matched_words(text,wanted):
                    matches.append(n)
            if len(matches)>1:
                return ("I have more than one matching version of that HTML source. "
                        "I won't pick a correction automatically. Use "
                        + " or ".join(f"Analyze document {n}: question" for n in matches)
                        + ", or Search documents to compare their text.")
    except (OSError,ValueError,UnicodeError):
        return None
    return None


def passages(application, message, limit=3, *, allow_competing_versions=False):
    """(title, passage) pairs that bear on the message, best first."""
    files = saved(application)
    literal = _literal_lookup(message)
    asked = re.search(r"\b(?:summari[sz]e|summary of|what'?s in|what is in)\b.*?\b(?:document|file)s?\b ?(\d+)?",
                      message, re.I)
    if asked and files and literal is None:
        number = int(asked.group(1) or len(files))
        if 1 <= number <= len(files):
            path = files[number - 1]
            try:
                return [(_title(path), p) for p in _parts(_projection_text(application,path))[:6]]
            except (OSError,ValueError,UnicodeError):
                return []
    wanted = _words(message)
    if not wanted and literal is None:
        return []
    # Same ranking as the original formula, with bounded active data.
    # Passages sharing exactly the same query-term intersection have equal
    # score; keep only the first limit entries of each signature.
    MAX_SIGNATURES = 512
    if limit <= 0:
        return []
    seen = dict.fromkeys(wanted, 0)
    groups = {}
    total = 0
    overflow = False
    try:
        verified_records=_html_records(application)
    except (OSError,ValueError,UnicodeError):
        verified_records=None
    competing=set().union(*_competing_projections(verified_records or [])) if not allow_competing_versions else set()
    if literal is not None:
        key=_literal_key(literal)
        if not key:
            return []
        # Exact quoted titles take precedence over body occurrences. Keep
        # competing-version/projection checks and return bounded original
        # text only; an absent phrase does not fall back to loose keywords.
        eligible_files=[p for p in files if p.name not in competing and
                        not (verified_records is None and p.name.lower().endswith((".html.txt",".htm.txt")))]
        exact=[p for p in eligible_files if _literal_key(_title(p))==key]
        matches=[]
        for path in exact or eligible_files:
            try:
                content=_projection_text(application,path,verified_records or [])
            except (OSError,ValueError,UnicodeError):
                continue
            for part in _parts(content):
                if exact or _literal_contains(part,key):
                    matches.append((_title(path),part))
                    if len(matches)>=limit:
                        return matches
        return matches
    def rows():
        for path in files:
            if path.name in competing:
                continue
            try:
                if verified_records is None and path.name.lower().endswith((".html.txt",".htm.txt")):
                    continue
                content=_projection_text(application,path,verified_records or [])
            except (OSError,ValueError,UnicodeError):
                continue
            for part in _parts(content):
                yield _title(path), part, frozenset(_matched_words(part,wanted))
    for idx, (title, part, match) in enumerate(rows()):
        total += 1
        for word in match:
            seen[word] += 1
        if not match or overflow:
            continue
        if match not in groups and len(groups) >= MAX_SIGNATURES:
            groups.clear()
            overflow = True
            continue
        bucket = groups.setdefault(match, [])
        if len(bucket) < limit:
            bucket.append((idx, title, part))
    from heapq import nlargest
    def score(match):
        return sum(math.log(1 + total / seen[w]) for w in match)
    if overflow:
        # Rare, many-term queries: recompute intersections, keep only top K.
        candidates = ((score(match), -idx, title, part)
                      for idx, (title, part, match) in enumerate(rows()) if match)
    else:
        candidates = ((score(match), -idx, title, part)
                      for match, bucket in groups.items() for idx, title, part in bucket)
    return [(title, part) for _, _, title, part in nlargest(limit, candidates)]


def install_pdf():
    if os.environ.get("MOCHI_OFFLINE_LOCK", "").strip() == "1":
        raise ValueError("Offline lock is active; PDF setup downloads are disabled.")
    subprocess.run([sys.executable, "-m", "pip", "install", "pypdf==7.4.2"], check=True)


def owner_command(prompt):
    command=prompt.strip().lower().rstrip(".?! ")
    return command in {"documents","show documents","my documents"} or bool(
        re.fullmatch(r"remove document \d{1,4}",command)
        or re.fullmatch(r"(?:document source|source document) \d{1,4}",command)
        or re.fullmatch(r"search documents:?\s+(.+)",command))


def handle(application, prompt, *, agent_id=None):
    """Return a reply if this is a document command, otherwise None."""
    command = prompt.strip().lower().rstrip(".?! ")
    if not owner_command(prompt):
        return None
    from .collective import local_owner
    if not local_owner(application,agent_id):
        return "Document records require authorized local owner access."
    files = saved(application)
    if command in ("documents", "show documents", "my documents"):
        listing = "\n".join(f"{n}. {_title(f)}" for n, f in enumerate(files, 1))
        return listing or "No documents yet. Use the Add document button."
    source = re.fullmatch(r"(?:document source|source document) (\d{1,4})",command)
    if source:
        from .packs import PrivateReference
        number=int(source[1])
        if not 1<=number<=len(files):
            return PrivateReference("There's no document with that number. Type documents.")
        try:
            path=files[number-1]
            linked=[r for r in _html_records(application) if r["projection"]==path.name and r["active"]]
            if not linked:
                return PrivateReference("This older document has no retained original HTML source record. I won't claim original integrity.")
            _projection_text(application,path,linked)
            lines=[f"- {r['source_name']}"+(f" — title: {r['title']}" if r["title"] else "")+f" | Original SHA-256 {r['sha256']} | {r['bytes']} bytes | {r.get('encoding','unknown')} | {'truncated projection' if r['truncated'] else 'complete readable projection'}" for r in linked]
            return PrivateReference("Local HTML source receipts (untrusted reference, not verified facts):\n"+"\n".join(lines))
        except (OSError,ValueError,UnicodeError):
            return PrivateReference("I couldn't verify that document's original and projection.")
    found = re.fullmatch(r"remove document (\d{1,4})", command)
    if found:
        number = int(found.group(1))
        if not 1 <= number <= len(files):
            return "There's no document with that number. Type 'documents'."
        path=files[number-1]
        from mochi.core import atomic_write_lease,atomic_json_write
        with atomic_write_lease(folder(application)):
            linked=[r for r in _html_records(application) if r["projection"]==path.name and r["active"]]
            for row in linked:
                row["active"]=False
                atomic_json_write(_html_root(application)/(row["sha256"]+".json"),row)
            path.unlink()
        application.clear_session_references("documents")
        return f"Removed {_title(path)}." + (" Original HTML retained privately; explicitly re-import it to restore reading." if linked else "")
    found = re.fullmatch(r"search documents:?\s+(.+)", command)
    if found:
        hits = passages(application, found.group(1), allow_competing_versions=True)
        return "\n\n".join(f"{t}: {p}" for t, p in hits) or "Nothing in your documents matched."
    return None


_ANALYZE_DOC = re.compile(r"(?:analy[sz]e|reason from) documents? (\d{1,4}(?:\s*(?:,|and)\s*\d{1,4}){0,2})\s*:\s*(.+)", re.I | re.S)
_ACCORDING_DOC = re.compile(r"according to document (\d{1,4})\s*,\s*(.+)", re.I | re.S)
_ANALYZE_TEXT = re.compile(r"analy[sz]e (?:text|html)\s*:\s*(.+?)(?:\n\s*|\s*\|\|\s*)question\s*:\s*(.+)", re.I | re.S)


def analysis_request(prompt):
    return isinstance(prompt, str) and bool(re.match(
        r"\s*(?:analy[sz]e (?:documents?|text|html)\b|reason from documents?\b|according to document\b)",
        prompt, re.I))


def analyze(application, owner, prompt):
    """Run the existing deterministic solver against explicitly selected data.

    No source text is sent to a provider, executed, or made a learned lesson.
    Every premise must fit the existing bounded grammar; never silently drop
    a contradictory or unrecognized sentence to produce an answer.
    """
    if not analysis_request(prompt):
        return None
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return {"text": "Document analysis requires authorized local owner access."}
    prompt = prompt.strip()
    document = _ANALYZE_DOC.fullmatch(prompt) or _ACCORDING_DOC.fullmatch(prompt)
    pasted = _ANALYZE_TEXT.fullmatch(prompt)
    if document:
        files = saved(application)
        indices = [int(number) for number in re.findall(r"\d+", document[1])]
        if len(indices) != len(set(indices)):
            return {"text": "Select each document only once; repeated material is not independent proof."}
        if any(not 1 <= index <= len(files) for index in indices):
            return {"text": "There's no document with that number. Type documents."}
        chosen = [files[index-1] for index in indices]
        sources = [_title(path) for path in chosen]
        source = ", ".join(sources)
        try:
            records=_html_records(application)
            text = "\n".join(_projection_text(application,path,records) for path in chosen)
        except (OSError, UnicodeError,ValueError):
            return {"text": "I couldn't read and verify the selected saved documents."}
        question = document[2].strip()
    elif pasted:
        text, question = pasted[1].strip(), pasted[2].strip()
        source = "pasted text"
        if re.match(r"analy[sz]e html\b", prompt, re.I):
            from mochi.ingestion import extract_html_text
            try:
                text = _without_addresses(extract_html_text(text))
            except ValueError as error:
                return {"text": str(error)}
            source = "pasted HTML"
        sources = [source]
    else:
        return {"text": "Use Analyze document 1: question, Analyze documents 1, 2: question (up to three), or Analyze text: passage || Question: your question (a newline before Question: also works)."}
    if not text.strip() or not question:
        return {"text": "I need both readable text and a question."}
    if not re.fullmatch(r"(?:who|which|what|where|is|how) [^.;!?\r\n]+\??", question, re.I):
        return {"text": "Ask one question about the selected text; put any extra premises in the supplied text instead."}
    if len(text) + len(question) > 1900:
        return {"text": f"{source} is too long for a single bounded reasoning pass. Paste the relevant complete excerpt with Analyze text: and Question:. I won't silently omit potential conflicting evidence."}
    # For this bounded command each nonempty line is a premise boundary.
    # Wrapped prose may need reformatting; do not drop unrecognized lines.
    premises = ". ".join(line.strip().rstrip(".") for line in text.splitlines() if line.strip())
    from . import offline_reasoning
    result = offline_reasoning.solve(premises.rstrip(". ") + ". " + question)
    if result is None:
        return {"text": f"I read {source}, but I can't establish the requested conclusion using my supported local reasoning patterns. Try explicit conditions, comparisons, containment, counts or logical rules. I haven't changed your saved knowledge or model weights."}
    review = ""
    if result.status == "supported":
        from . import memory
        from mochi import consolidation
        taught = memory.matching_lessons(application, owner, question)
        if taught:
            proposed = consolidation.statement_normalized(result.answer)
            agrees = all(consolidation.statement_normalized(answer) == proposed for _, _, answer in taught)
            review = ("\nLocal teaching comparison: " +
                      ("same normalized wording; not independent proof." if agrees else
                       "saved owner lesson wording or claim differs; review needed.") +
                      " Use Check lesson: question = proposed answer to inspect it.")
    return {
        "text": (f"From {source} (conditional on the supplied information being correct): {result.render()}\n"
                 + result.detail() + review),
        "reasoning": {"operation": result.operation, "status": result.status,
                      "evidence": list(result.evidence), "explanation": result.detail(),
                      "source": "local_document_deduction", "document": source, "documents": sources},
    }
