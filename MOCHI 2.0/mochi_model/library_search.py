"""Explicit local location search; no answer generation, learning or extraction.

The shelf is searchable as references, not evidence that books were fitted
into model weights. Every hit identifies its current source and reader
location. The index is transient, bounded, and never stores passage text.
"""
from __future__ import annotations

from dataclasses import dataclass
from heapq import nsmallest
from itertools import islice
import hashlib
import json
import re

from . import academy, consent, documents, packs, reference_preflight as refs
from .model import corpus

PAGE_SIZE=10
MAX_PAGES=10
MAX_PRIVATE_FILES=128
MAX_PRIVATE_BYTES=24_000_000
MAX_SOURCE_BYTES=20_000_000
COMMAND=re.compile(r"search (library|references|books|training)\s*:\s*(.{1,240})",re.I)
HELP={"search library","search books","search training","search references","library search"}
ERRORS=(OSError,ValueError,KeyError,TypeError,UnicodeError,EOFError,RuntimeError,RecursionError)


def _flat(text):
    return " ".join(text.split())


def _safe(value,max_chars=180):
    # Metadata is displayed as data, never interpreted as a command.
    return _flat(str(value))[:max_chars]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _matcher(query):
    value=_flat(query).casefold()
    left=r"(?<!\w)" if value[0].isalnum() else ""
    right=r"(?!\w)" if value[-1].isalnum() else ""
    pattern=re.compile(left+re.escape(value)+right)
    return pattern


@dataclass(frozen=True)
class Hit:
    priority:int
    kind:str
    title:str
    location:str
    receipt:str


def _row_key(hit):
    return (hit.priority,hit.kind,hit.title.casefold(),hit.location.casefold(),hit.receipt)


def _reader_key(key):
    return "front matter" if key=="front" else key


class Search:
    def __init__(self,application,query):
        self.app=application
        self.pattern=_matcher(query)
        self.match=lambda text:bool(self.pattern.search(_flat(str(text)).casefold()))
        self.query_chars=len(_flat(query).casefold())
        self.skipped=0
        self.withheld=0
        self.hits=0

    def row(self,priority,kind,title,location,receipt):
        # Source metadata is untrusted data just like passage bodies. A
        # harmless query must not cause a credential-like value or protected
        # internal request in a title/topic/receipt to be echoed. Check
        # before truncation and again on the emitted projection, including
        # field boundaries. Legitimate neutral labels such as "password
        # guide" are not credential assignments.
        raw=" ".join(_flat(str(field)) for field in (title,location,receipt))
        projected=(_safe(title,240),_safe(location,260),_safe(receipt,400))
        emitted=" ".join(projected)
        try:
            raw.encode("utf-8");emitted.encode("utf-8")
        except UnicodeError:
            self.skipped+=1
            return None
        if consent.protected_memory_text(raw) or consent.protected_memory_text(emitted):
            self.withheld+=1
            return None
        self.hits+=1
        return Hit(priority,kind,*projected)

    def page_hits(self,pages):
        previous=""
        for number,page in enumerate(pages,1):
            current=_flat(page).casefold()
            if number>1:
                tail=previous[-self.query_chars-2:]
                joined=tail+" "+current[:self.query_chars+2]
                boundary=len(tail)
                if any(m.start()<boundary and m.end()>boundary+1 for m in self.pattern.finditer(joined)):
                    yield number-1,f"reader pages {number-1}–{number}"
            if self.pattern.search(current):
                yield number,""
            previous=current

    def _academy(self):
        # Generic catalog and reader, including newly registered compressed
        # editions. The reader verifies the selected edition on each read.
        try:
            root=academy.ROOT.parent.parent
            manifest=refs.parse(refs.local_bytes(root,refs.MANIFEST,32_000))
            catalog_path="mochi_model/academy_data/catalog.json"
            refs.verify_bytes(catalog_path,refs.local_bytes(root,catalog_path,100_000),manifest[catalog_path])
            catalog=academy.catalog()
        except ERRORS:
            self.skipped+=1;return
        for ident,info in catalog.items():
            try:
                # Existing local file editions must be regular files; the
                # companion archive owns its own member/asset validation.
                if not re.fullmatch(r"[a-z0-9-]{1,80}",ident):
                    raise ValueError("Invalid Academy identifier")
                if not info.get("archive"):
                    name=info["file"]
                    if name not in {ident+".txt",ident+".txt.gz"}:
                        raise ValueError("Invalid Academy filename")
                    pinned=manifest["mochi_model/academy_data/"+name]
                    if pinned!=(info["bytes"],info["sha256"]):
                        raise ValueError("Academy catalog edition differs from the reference manifest")
                    file=academy.ROOT/name
                    if academy.ROOT.is_symlink() or getattr(academy.ROOT,"is_junction",lambda:False)():
                        raise ValueError("Redirected Academy folder")
                    stamp=documents._ordinary_stamp(file)
                raw=academy._text(ident)
                if not info.get("archive") and documents._ordinary_stamp(file)!=stamp:
                    raise ValueError("Academy source changed during search")
                title=info["title"]+" — "+info["author"]
                receipt=f"{info['kind']}; edition SHA-256 {info['sha256']}; source: {info.get('source','local catalog, no external source recorded')}"
                if any(self.match(v) for v in (title,ident,*info.get("title_aliases",()))):
                    yield self.row(0,"Academy book",title,f"Book: {ident} 1",receipt)
                if info.get("archive")=="academy-italian.zip":
                    for section in academy.italian_sections(ident,raw):
                        kind,number=section["kind"],section["number"]
                        heading=section["display_heading"]
                        if self.match(f"{kind.title()} {number}: {heading}"):
                            yield self.row(1,f"Academy {kind}",title,
                                f"{heading} — Book: {ident} {kind} {number}; printed page {section['printed_page']}",receipt)
                # Same chapter grammar as academy.chapter_reference. If a
                # sequential index is not verified, use actual reader pages.
                matches=[m for m in academy._CHAPTER_HEADER.finditer(raw) if not re.search(r" {2,}\d+$",m.group(2))]
                if not all((m[1]==str(i) or (i<=len(academy._ROMAN) and m[1]==academy._ROMAN[i-1]))
                           and m[2].strip()==m[2] and m[2].upper()==m[2]
                           for i,m in enumerate(matches,1)):
                    matches=[]
                for number,m in enumerate(matches,1):
                    if self.match(f"Chapter {number}: {m[2]}"):
                        yield self.row(1,"Academy chapter",title,
                                       f"{m[2]} — Book: {ident} 1, then Chapter {number}",receipt)
                for number,span in self.page_hits(academy._pages_for_text(raw)):
                    yield self.row(2,"Academy passage",title,f"Book: {ident} {number}"+(f"; {span}" if span else ""),receipt)
            except ERRORS:
                self.skipped+=1

    def _originals(self):
        for ident,title in packs.ORIGINAL_TITLES.items():
            try:
                filename,_,digest,_,kind=packs.ORIGINAL_BOOKS[ident]
                sections=packs._full_sections(ident)
                receipt=f"{filename}; pinned original SHA-256 {digest}"
                if self.match(title) or self.match(ident) or self.match(filename):
                    listing="sections" if kind=="TEXT" else "chapters"
                    yield self.row(0,"Original book",title,f"Book: {ident} {listing}",receipt)
                for key,heading,paras in sections:
                    command=f"Book: {ident} {_reader_key(key)}"
                    if self.match(key+" "+heading):
                        yield self.row(1,"Original chapter/section",title,heading+" — "+command+" page 1",receipt)
                    for number,span in self.page_hits(packs._section_pages(paras)):
                        yield self.row(2,"Original passage",title,f"{command} page {number}"+(f"; {span}" if span else ""),receipt)
            except ERRORS:
                self.skipped+=1

    def _foundation(self):
        try:
            info,_,rows=academy._foundations()
            for ident,row in rows.items():
                if any(self.match(v) for v in (row["topic"],row["term"],row["question"],row["answer"],*row["aliases"])):
                    yield self.row(1,"Academy foundation card",info["title"],
                                   f"Card {ident}: {row['question']}",
                                   f"edition {info['edition']}; SHA-256 {refs.FOUNDATIONS_ROW[1]}; {info['sources'][row['source']]}")
        except ERRORS:
            self.skipped+=1
        try:
            geo,_=academy._geography()
            for code,row in geo["countries"].items():
                if any(self.match(v) for v in (row["name"],code,*row["aliases"])):
                    yield self.row(1,"Academy geography","Verified local geography reference",
                                   f"Country {row['name']} ({code}); card {row['foundation_card']}",
                                   f"edition checked {geo['checked']}; SHA-256 {refs.GEOGRAPHY_ROW[1]}")
        except ERRORS:
            self.skipped+=1

    def _pack_rows(self,pack,receipt):
        ident=pack["id"];title=pack["title"]
        if (not isinstance(ident,str) or not re.fullmatch(r"[a-z0-9-]{1,80}",ident)
                or not isinstance(title,str) or not 0<len(title)<=180):
            raise ValueError("Invalid pack identity")
        knowledge=pack["knowledge"];speech=pack["speech"]
        if not isinstance(knowledge,list) or not isinstance(speech,list) or len(knowledge)>packs.MAX_ENTRIES or len(speech)>packs.MAX_ENTRIES:
            raise ValueError("Invalid pack entry count")
        aliases=packs._aliases(pack.get("aliases",[]))
        # Validate every eligible entry in this bounded local snapshot before
        # yielding any result. A later unreadable field must not leave
        # earlier rows and the pack title presented as usable locations
        # from a snapshot that failed validation.
        readable=[]
        for index,row in enumerate(knowledge,1):
            if not isinstance(row,dict) or row.get("review") is not False or row.get("status") not in packs.LABELS:
                continue
            topic=packs._text(row,"topic",80); source=packs._text(row,"source",120)
            keys=packs._keys(row)
            body=packs._text(row,"text",2000)
            readable.append((index,topic,source,keys,body,row["status"]))
        reading=[]
        for i,row in enumerate(speech,1):
            if not isinstance(row,dict) or row.get("review"):
                continue
            heading=packs._text(row,"title",80)
            reading.append((i,heading,packs._text(row,"text",1500)))
        if any(self.match(v) for v in (title,ident,*aliases)):
            yield self.row(0,"Reference pack",title,f"Pack info {ident}",receipt)
        for index,topic,source,keys,body,status in readable:
            if any(self.match(v) for v in (topic,*keys,body)):
                yield self.row(1 if self.match(topic) else 2,"Pack study topic",title,
                               f"Entry {index}; Study {ident}: {topic}",f"{receipt}; {source}; {packs.LABELS[status]}")
        for i,heading,body in reading:
            if self.match(heading) or self.match(body):
                yield self.row(2,"Pack reading chunk",title,
                               f"Reading chunk {i}: {heading}; select pack {ident}, then Next part",
                               receipt+"; authored reading, not verified fact")

    def _packs(self):
        # Read only bounded owner copies, not arbitrary ZIP names/paths.
        root=packs.folder(self.app)
        budget=MAX_PRIVATE_BYTES
        if root.is_symlink() or getattr(root,"is_junction",lambda:False)():
            self.skipped+=1;return
        paths=list(islice(root.glob("*.json"),MAX_PRIVATE_FILES+1))
        if len(paths)>MAX_PRIVATE_FILES:
            self.skipped+=1
            paths=[]  # do not claim a stable partial inventory
        for path in sorted(paths):
            try:
                stamp=documents._ordinary_stamp(path)
                if stamp[0]>budget:raise ValueError("Pack budget exhausted")
                raw=documents._bounded_file(path,min(8_000_000,budget))
                budget-=len(raw)
                pack=json.loads(raw,object_pairs_hook=packs._unique_object)
                if not isinstance(pack,dict) or pack["id"]!=path.stem:
                    raise ValueError("Pack filename mismatch")
                about=pack.get("about",{})
                if not isinstance(about,dict):raise ValueError("Invalid pack metadata")
                receipt=f"installed reference copy; version {_safe(about.get('version','unknown'))}; observed SHA-256 {_sha(raw)}"
                yield from self._pack_rows(pack,receipt)
            except ERRORS:
                self.skipped+=1
        for ident in packs.BUNDLED_PACKS:
            if packs._present_target(self.app,ident) or packs._mount_disabled(self.app,ident):
                continue
            pack=packs._mounted_pack(self.app,ident)
            if pack is None:
                self.skipped+=1;continue
            try:
                receipt=f"verified bundled reference; version {_safe(pack['about'].get('version','unknown'))}; archive SHA-256 {pack['_archive_sha256']}"
                yield from self._pack_rows(pack,receipt)
            except ERRORS:
                self.skipped+=1

    def _documents(self):
        root=documents.folder(self.app)
        if root.is_symlink() or getattr(root,"is_junction",lambda:False)():
            self.skipped+=1;return
        if len(list(islice(root.glob("*.txt"),MAX_PRIVATE_FILES+1)))>MAX_PRIVATE_FILES:
            self.skipped+=1;return
        files=documents.saved(self.app)
        budget=MAX_PRIVATE_BYTES
        try:
            if getattr(documents._html_root(self.app),"is_junction",lambda:False)():
                raise ValueError("Redirected HTML originals")
            records=documents._html_records(self.app)
        except ERRORS:
            self.skipped+=1;return
        for number,path in enumerate(files,1):
            try:
                stamp=documents._ordinary_stamp(path)
                if stamp[0]>budget:raise ValueError("Document budget exhausted")
                text=documents._projection_text(self.app,path,records)
                budget-=stamp[0]
                if documents._ordinary_stamp(path)!=stamp:raise ValueError("Document changed")
                title=documents._title(path)
                linked=[r for r in records if r["projection"]==path.name and r["active"]]
                receipts= [(f"verified original HTML SHA-256 {r['sha256']}; projection {'truncated' if r['truncated'] else 'complete'}",
                            r["source_name"]+(" — "+r["title"] if r["title"] else "")) for r in linked] or [
                            (f"unverified extracted text; projection SHA-256 {_sha(text.encode('utf-8'))}",title)]
                for receipt,label in receipts:
                    if self.match(label) or self.match(title):
                        yield self.row(0,"Owner document",label,f"Document {number}; source: Document source {number}",receipt)
                    for part,span in self.page_hits(documents._parts(text)):
                        # For projections these are passage numbers, not
                        # original PDF or print page numbers.
                        location=f"Document {number}; passage {part}"
                        if span:location+="; "+span.replace("reader pages","passages")
                        yield self.row(2,"Owner document",label,location+"; Search documents: phrase",receipt)
            except ERRORS:
                self.skipped+=1

    def _training_file(self,path,label,receipt,raw):
        text=raw.decode("utf-8-sig").replace("\r\n","\n").replace("\r","\n")
        if "\x00" in text:raise ValueError("Invalid corpus text")
        if self.match(path.name):
            yield self.row(0,label,path.name,"Local file title",receipt)
        for number,part in enumerate(corpus._paragraphs(text),1):
            if number>corpus.MAX_PARAGRAPHS:raise ValueError("Too many corpus paragraphs")
            if self.match(part):
                source=re.match(r"\[Source: ([^\]\r\n]{1,180})\]",part)
                location=f"Paragraph {number}"+(f"; source label {_safe(source[1])}" if source else "")
                yield self.row(1,label,path.name,location,receipt)

    def _training(self):
        root=corpus.PACKAGE_ROOT
        manifest={}
        if root.is_symlink() or getattr(root,"is_junction",lambda:False)():
            self.skipped+=1;return
        try:
            if (root/"build").is_symlink() or getattr(root/"build","is_junction",lambda:False)():
                raise ValueError("Redirected corpus folder")
            manifest=json.loads(documents._bounded_file(root/"build"/"corpus_manifest.json",2_000_000),object_pairs_hook=packs._unique_object)
            if not isinstance(manifest,dict):raise ValueError("Invalid corpus manifest")
            path=root/"build"/"corpus.txt"
            raw=documents._bounded_file(path,MAX_SOURCE_BYTES)
            digest=_sha(raw.replace(b"\r\n",b"\n"))
            if (manifest.get("corpus_file")!="corpus.txt" or manifest.get("corpus_sha256") not in (digest,_sha(raw))
                    or manifest.get("schema_version") not in (1,2)):
                raise ValueError("Corpus manifest mismatch")
            sources=manifest.get("sources")
            if not isinstance(sources,list) or len(sources)>128:
                raise ValueError("Invalid corpus source manifest")
            yield from self._training_file(path,"Prepared corpus",f"manifest-matched SHA-256 {manifest['corpus_sha256']}; not proof of weight exposure",raw)
        except ERRORS:
            self.skipped+=1
            manifest={}
        known={row["name"]:row.get("sha256") for row in manifest.get("sources",[]) if isinstance(row,dict) and isinstance(row.get("name"),str)}
        budget=MAX_SOURCE_BYTES
        for name in corpus.DEFAULT_SOURCES:
            try:
                path=root/name
                raw=documents._bounded_file(path,budget)
                budget-=len(raw)
                digest=_sha(raw)
                status="manifest-listed edition" if known.get(name)==digest else "current file, not matched to corpus manifest"
                yield from self._training_file(path,"Default training source",f"{status}; SHA-256 {digest}; not proof of weight exposure",raw)
            except ERRORS:
                self.skipped+=1
        try:
            name="mochi_model/academy_data/training_qa.txt"
            rows=refs.parse(refs.local_bytes(refs.ROOT,refs.MANIFEST,32_000))
            raw=refs.local_bytes(refs.ROOT,name)
            refs.verify_bytes(name,raw,rows[name])
            yield from self._training_file(root/"academy_data"/"training_qa.txt","Optional Academy QA",
                                          f"reference/export, not default weight-training corpus; SHA-256 {rows[name][1]}",raw)
        except ERRORS:
            self.skipped+=1

    def entries(self,scope):
        if scope!="training":
            yield from self._academy()
            yield from self._originals()
            if scope!="books":
                yield from self._foundation()
                yield from self._packs()
                yield from self._documents()
        if scope!="books":
            yield from self._training()


def handle(application,agent_id,prompt):
    """Explicit command only; owner authority checked before material access."""
    raw=prompt.strip()
    command=COMMAND.fullmatch(raw)
    if not command and raw.casefold() not in HELP and not re.match(r"^search (?:library|references|books|training)\s*:",raw,re.I):
        return None
    from .collective import local_owner
    if not local_owner(application,agent_id):
        return packs.PrivateReference("Library material search requires authorized local owner access.")
    if not command:
        return packs.PrivateReference("Search library: phrase — all local reference and training-source locations. Search books: phrase — books and chapters only. Search training: phrase — prepared corpus, default source files, and optional Academy QA. Add | page 2 for more exact locations. Search is offline; no model or material writes. Disabled packs, held review entries, lexical dictionaries and evaluation decks are not searched here.")
    scope,query=command.groups()
    scope=scope.casefold()
    if scope=="references":scope="library"
    page=1
    invalid="Use a literal phrase of 3–180 characters and page 1–10. No search was run."
    if re.search(r"\|\s*page\b",query,re.I):
        match=re.fullmatch(r"(.+?)\s*\|\s*page ([1-9]\d?)",query,re.I)
        if not match or re.search(r"\|\s*page\b",match[1],re.I):
            return packs.PrivateReference(invalid)
        query=match[1];page=int(match[2])
    query=_flat(query.strip()).strip('"')
    if not 1<=page<=MAX_PAGES or not 3<=len(query)<=180 or len(re.findall(r"[\w]",query))<3:
        return packs.PrivateReference(invalid)
    if consent.protected_memory_text(query):
        return packs.PrivateReference("Protected search phrase withheld. No search was run.")
    search=Search(application,query)
    ranked=nsmallest(page*PAGE_SIZE,(r for r in search.entries(scope) if r is not None),key=_row_key)
    shown=ranked[(page-1)*PAGE_SIZE:]
    lines=["Offline source locations — literal matches, not generated answers or proof of training."]
    if shown:
        lines.extend(f"- {r.kind}: {r.title} | {r.location}\n  {r.receipt}" for r in shown)
        lines.append(f"Page {page}; {search.hits} matching locations. Distinct editions and passages remain separate.")
        if search.hits>page*PAGE_SIZE:
            lines.append(("Narrow the phrase to view further locations." if page==MAX_PAGES else
                          f"More: Search {scope}: {query} | page {page+1}"))
    else:
        lines.append("No literal matching location on this page." if search.hits else "No literal matching location in the checked local sources.")
    if search.skipped:
        lines.append(f"{search.skipped} source(s) unavailable, unverified or outside this search budget; no claim of exhaustive coverage.")
    if search.withheld:
        lines.append("One or more matching locations contained protected metadata and were withheld; no claim of exhaustive coverage.")
    return packs.PrivateReference("\n".join(lines),book_selection=False,source_text="Locations and source receipts listed in the offline search result; no sources were sent to a model.")
