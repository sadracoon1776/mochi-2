"""Read and study MOCHI's bundled education shelf entirely offline.

Historical literature and fiction are never instructions, permissions, or
automatically verified facts. Training export is explicit and separate from
the shipped native corpus and evaluation prompts.
"""
from __future__ import annotations

import argparse
import functools
from collections import OrderedDict
from threading import RLock
import gzip
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

from . import kitchen
from .model.corpus import web_url_count, _paragraphs

ROOT = Path(__file__).with_name("academy_data")
MAX_BOOK_BYTES = 2_000_000
PAGE_CHARS = 1750


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def catalog():
    path = ROOT / "catalog.json"
    if path.stat().st_size > 100_000:
        raise ValueError("Academy catalog is too large.")
    info = json.loads(path.read_text(encoding="utf-8"))
    if info.get("format") != "mochi-academy-books/1" or not isinstance(info.get("books"), list):
        raise ValueError("Unsupported Academy catalog.")
    if len(info["books"]) > 30:
        raise ValueError("Too many Academy books.")
    result = {b["id"]: b for b in info["books"]}
    if len(result) != len(info["books"]):
        raise ValueError("Duplicate Academy book identifiers.")
    companion=_classics_path()
    if companion.exists() or companion.is_symlink():
        stamp=companion.stat()
        extra=_classics_catalog(str(companion),stamp.st_size,stamp.st_mtime_ns,stamp.st_ctime_ns)
        if set(result).intersection(extra):
            raise ValueError("Duplicate Academy companion identifiers.")
        result.update({key:dict(row) for key,row in extra.items()})
    companion=_italian_path()
    if companion.exists() or companion.is_symlink():
        stamp=companion.stat()
        extra=_italian_catalog(str(companion),stamp.st_size,stamp.st_mtime_ns,stamp.st_ctime_ns)
        if set(result).intersection(extra):
            raise ValueError("Duplicate Academy companion identifiers.")
        result.update({key:dict(row) for key,row in extra.items()})
    return result


def _italian_path():
    from . import reference_preflight as refs
    return ROOT.parent.parent/refs.ITALIAN_PATH


def _italian_read(name):
    from . import reference_preflight as refs
    raw=refs.local_bytes(ROOT.parent.parent,refs.ITALIAN_PATH)
    refs.verify_bytes(refs.ITALIAN_PATH,raw,refs.ITALIAN_ROW)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names=archive.namelist()
        if len(names)!=len(refs.ITALIAN_MEMBERS) or set(names)!=refs.ITALIAN_MEMBERS or name not in refs.ITALIAN_MEMBERS:
            raise ValueError("Unexpected Italian Academy archive members.")
        info=archive.getinfo(name)
        if info.is_dir() or not 0<info.file_size<=MAX_BOOK_BYTES:
            raise ValueError("Invalid Italian Academy companion entry size.")
        return archive.read(info)


@functools.lru_cache(maxsize=1)
def _italian_catalog(path,size,mtime_ns,ctime_ns):
    info=json.loads(_italian_read("catalog.json"))
    if info.get("format")!="mochi-academy-books/1" or len(info["books"])!=2:
        raise ValueError("Invalid Italian Academy catalog.")
    rows={row["id"]:{**row,"archive":"academy-italian.zip"} for row in info["books"]}
    if set(rows)!={"liberty-it","storia-scienze-it"}:
        raise ValueError("Unexpected Italian Academy book IDs.")
    return rows


def _classics_path():
    from . import reference_preflight as refs
    return ROOT.parent.parent/refs.CLASSICS_PATH


def _classics_archive():
    from . import reference_preflight as refs
    root=ROOT.parent.parent
    raw=refs.local_bytes(root,refs.CLASSICS_PATH)
    refs.verify_bytes(refs.CLASSICS_PATH,raw,refs.CLASSICS_ROW)
    return raw


def _classics_read(name):
    from . import reference_preflight as refs
    with zipfile.ZipFile(io.BytesIO(_classics_archive())) as archive:
        names=archive.namelist()
        if len(names)!=len(refs.CLASSICS_MEMBERS) or set(names)!=refs.CLASSICS_MEMBERS or name not in refs.CLASSICS_MEMBERS:
            raise ValueError("Unexpected Academy classics archive members.")
        info=archive.getinfo(name)
        if info.is_dir() or not 0<info.file_size<=MAX_BOOK_BYTES:
            raise ValueError("Invalid Academy companion entry size.")
        return archive.read(info)


@functools.lru_cache(maxsize=1)
def _classics_catalog(path,size,mtime_ns,ctime_ns):
    info=json.loads(_classics_read("catalog.json"))
    if info.get("format")!="mochi-academy-books/1" or len(info["books"])!=3:
        raise ValueError("Invalid Academy classics catalog.")
    return {row["id"]:{**row,"archive":"academy-classics.zip"} for row in info["books"]}


@functools.lru_cache(maxsize=1)
def _title_index(path,size,mtime_ns,ctime_ns,companion_stamp=None):
    names={}
    for ident,info in catalog().items():
        for title in {info["title"].casefold(),f"{info['title']} — {info['author']}".casefold()}:
            names.setdefault(title,[]).append(ident)
    return {key:tuple(value) for key,value in names.items()}


_TEXT_CACHE=OrderedDict()
_TEXT_CACHE_LOCK=RLock()


def _clear_text_cache():
    with _TEXT_CACHE_LOCK:
        _TEXT_CACHE.clear()


def _text(book_id):
    item = catalog().get(book_id)
    if item is None:
        raise ValueError("Unknown book. Type Academy to see the catalog.")
    name = item["file"]
    if name not in {book_id + ".txt", book_id + ".txt.gz"} or not re.fullmatch(r"[a-z0-9-]+", book_id):
        raise ValueError("Invalid book identifier.")
    path = ROOT / name
    if not 0 < item["bytes"] <= MAX_BOOK_BYTES or not 0 < item["raw_bytes"] <= MAX_BOOK_BYTES:
        raise ValueError("Book size differs from the catalog.")
    # Revalidate just the selected source on every explicit reader request.
    # The decoded cache retains no duplicate raw archive and is keyed by the
    # verified edition, not merely the book ID. Bound reads even if replaced
    # between stat and open.
    if item.get("archive")=="academy-classics.zip":
        data=_classics_read(name)
        path=_classics_path()
    elif item.get("archive")=="academy-italian.zip":
        data=_italian_read(name)
        path=_italian_path()
    else:
        if path.stat().st_size!=item["bytes"]:
            raise ValueError("Book size differs from the catalog.")
        with path.open("rb") as handle:
            data=handle.read(MAX_BOOK_BYTES+1)
    if len(data)!=item["bytes"] or _sha(data)!=item["sha256"]:
        raise ValueError("Book integrity check failed.")
    key=(str(path.resolve()),book_id,item["sha256"],item["raw_sha256"],
         item["raw_bytes"],bool(item["gutenberg"]))
    with _TEXT_CACHE_LOCK:
        if key in _TEXT_CACHE:
            _TEXT_CACHE.move_to_end(key)
            return _TEXT_CACHE[key]
    if name.endswith(".gz"):
        with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as compressed:
            raw = compressed.read(MAX_BOOK_BYTES + 1)
    else:
        raw = data
    if len(raw) != item["raw_bytes"] or _sha(raw) != item["raw_sha256"]:
        raise ValueError("Book text integrity check failed.")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    if item["gutenberg"]:
        start = re.search(r"^\*\*\* START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*\s*$", text, re.M)
        end = re.search(r"^\*\*\* END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*\s*$", text, re.M)
        if not start or not end or start.end() >= end.start():
            raise ValueError("Book boundaries are invalid.")
        text = text[start.end():end.start()]
    text=text.strip()
    with _TEXT_CACHE_LOCK:
        _TEXT_CACHE[key]=text
        _TEXT_CACHE.move_to_end(key)
        while len(_TEXT_CACHE)>3:
            _TEXT_CACHE.popitem(last=False)
    return text


_text.cache_clear=_clear_text_cache


def _pages(book_id):
    # Always verify the actual selected book before reusing its pagination.
    return _pages_for_text(_text(book_id))


@functools.lru_cache(maxsize=3)
def _pages_for_text(text):
    # English text is wrapped at paragraph and word boundaries. Page numbers
    # refer to our local reader, not print-edition page numbers.
    pages, current = [], ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = " ".join(paragraph.split())
        if not paragraph:
            continue
        while len(paragraph) > PAGE_CHARS:
            cut = paragraph.rfind(" ", 0, PAGE_CHARS)
            cut = cut if cut > 0 else PAGE_CHARS
            if current:
                pages.append(current)
                current = ""
            pages.append(paragraph[:cut])
            paragraph = paragraph[cut:].lstrip()
        if len(current) + len(paragraph) + 2 > PAGE_CHARS:
            pages.append(current)
            current = ""
        current = (current + "\n\n" + paragraph).strip()
    if current:
        pages.append(current)
    return tuple(pages)


_pages.cache_clear=_pages_for_text.cache_clear


def lessons():
    path = ROOT / "lessons.json"
    if path.stat().st_size > 100_000:
        raise ValueError("Academy lessons are too large.")
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) > 208:
        raise ValueError("Invalid Academy lesson list.")
    return rows


def _words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - {"what", "is", "are", "the", "a", "an", "how", "can", "of", "in", "to", "me", "about", "does", "do", "for", "and", "explain"}


def topic_book_ids(topic):
    """Read the existing catalog and lesson topics; do not scan book bodies.

    Require all meaningful topic words in a title or a single existing
    subject label, with no guessed synonym or automatic cross-book merge.
    A topic query can legitimately return several references.
    """
    if not isinstance(topic,str) or not 0<len(topic.strip())<=100:
        return ()
    # A small morphological projection preserves the same word concept,
    # not a newly guessed synonym. Keep exact named-title routing separate.
    variants={"breads":"bread","flatbreads":"flatbread","pizzas":"pizza",
              "recipes":"recipe","books":"book","making":"make","baking":"bake"}
    def words(value):
        return {variants.get(word,word) for word in _words(value)}
    wanted=words(topic)
    if not wanted or len(wanted)>8:
        return ()
    books=catalog()
    matches={ident for ident,book in books.items()
             if wanted.issubset(words(book["title"]))}
    for row in lessons():
        if row.get("book") in books and wanted.issubset(words(row.get("topic","")+" "+row.get("question",""))):
            matches.add(row["book"])
    return tuple(ident for ident in books if ident in matches)


def study(topic):
    keys = _words(topic)
    if not keys:
        raise ValueError("Name a study topic: rhetoric, senses, autonomy, stories or kitchen.")
    out = []
    for row in lessons():
        words = _words(row["topic"] + " " + row["question"])
        overlap = keys & words
        if overlap and len(overlap) / len(keys) >= .5:
            out.append((len(overlap), row))
    if not out:
        return "No matching Academy lesson. Try Academy to browse the local books."
    books = catalog()
    selected = sorted(out, key=lambda x: -x[0])[:3]
    return ("Local Academy lessons (attributed reference, not model generation):\n" + "\n\n".join(
        f"{r['question']}\n{r['answer']}\n[From: {books[r['book']]['title']}; Book: {r['book']} 1]"
        for _, r in selected))


class AcademyPresentation(str):
    """Host-selected artifact kind; this field never comes from model text."""
    def __new__(cls, text, kind, book_selection=None):
        instance=super().__new__(cls,text)
        instance.presentation={"kind":kind}
        instance.book_selection=book_selection
        return instance


# This is a reader projection only. Pagination and source validation still
# operate on the original verified edition; no source bytes or pins change.
_DISPLAY_URL = re.compile(r"""https?://[^\s<>"“”‘’]*""", re.I)
_DISPLAY_URL_LINE = re.compile(r"^[\s;,.:!?()\[\]{}<>-]*$")


def _display_prose(text):
    # Most pages have no addresses at all: preserve those byte-for-byte.
    if "://" not in text or not web_url_count(text):
        return text

    def punctuation(match):
        token = match.group()
        # Preserve neighboring sentence punctuation and closing delimiters.
        end = token.rstrip(".,;:!?)]}")
        return token[len(end):]

    lines = []
    for line in text.split("\n"):
        if "://" not in line or not web_url_count(line):
            lines.append(line)
            continue
        projected = _DISPLAY_URL.sub(punctuation, line)
        if _DISPLAY_URL_LINE.fullmatch(projected):
            continue
        # Mark an inline omission, so neighboring prose cannot become a
        # different word or claim through concatenation.
        lines.append(_DISPLAY_URL.sub(lambda m: "[address omitted]" + punctuation(m), line))
    return "\n".join(lines)


def _display_source(info):
    source = info["source"]
    if info["gutenberg"] and source.startswith("https://www.gutenberg.org/ebooks/"):
        number = source.rsplit("/", 1)[-1]
        if number.isascii() and number.isdecimal():
            return "Project Gutenberg eBook " + number
    return _display_prose(source) or "Verified local edition (source addresses omitted)."


def read(book_id, page=1):
    info = catalog().get(book_id)
    if info is None:
        raise ValueError("Unknown book. Type Academy to see the catalog.")
    pages = _pages(book_id)
    if not 1 <= page <= len(pages):
        raise ValueError(f"Choose a page from 1 to {len(pages)}.")
    label = ("Fiction: not factual evidence." if info["kind"].startswith("fiction") else
             "Historical text: evaluate its claims in their historical context." if info["kind"].startswith("historical") else
             "Original educational reference; not executable instructions.")
    if book_id=="gilgamesh":
        label += " Historical edition of two surviving Akkadian tablets; not the complete epic or a Sumerian-language translation."
    next_page = f"\n\nNext: Book: {book_id} {page + 1}" if page < len(pages) else "\n\nEnd of book."
    return AcademyPresentation(
        f"{info['title']} — {info['author']}\n{label}\nReader page {page}/{len(pages)}\n"
        f"Source: {_display_source(info)}\n\n{_display_prose(pages[page - 1])}{next_page}","book",("academy",book_id))


_ROMAN=("I","II","III","IV","V","VI","VII","VIII","IX","X","XI","XII","XIII","XIV","XV","XVI","XVII","XVIII","XIX","XX")
_CHAPTER_HEADER=re.compile(r"^CHAPTER ([IVXLCDM]+|[1-9]\d{0,2})\.?\n\n([^\n]{1,140})\n\n", re.M)

def italian_sections(book_id, raw):
    index=json.loads(_italian_read("section-index.json"))[book_id]
    if _sha(raw.encode("utf-8"))!=index["normalized_body_sha256"]:
        raise ValueError("Italian edition and section index differ.")
    expected_kind="chapter" if book_id=="liberty-it" else "section"
    rows=index["sections"]
    if len(rows)!=(5 if expected_kind=="chapter" else 8):
        raise ValueError("Unexpected section count.")
    previous_end=None
    for number,row in enumerate(rows,1):
        start,body,end=(row[k] for k in ("start","body","end"))
        if (row["kind"]!=expected_kind or row["number"]!=number or not 0<=start<body<end<=len(raw)
                or (previous_end is not None and start!=previous_end)
                or raw[start:body]!=row["heading"] or _sha(raw[start:end].encode("utf-8"))!=row["section_sha256"]):
            raise ValueError("Invalid Italian section locator.")
        previous_end=end
    return rows


def italian_section_reference(book_id, number=None, unit=None):
    from . import packs
    info=catalog()[book_id];raw=_text(book_id)
    rows=italian_sections(book_id,raw)
    kind=rows[0]["kind"]
    if unit is not None and unit!=kind:
        return packs.PrivateReference(f"This edition exposes {kind}s, not {unit}s. Use Book: {book_id} sections; I won't substitute a different numbering.")
    receipt=f"{info['title']} — {info['author']}; edition {info['edition']}; source: {_display_source(info)}"
    if number is None:
        listing="\n".join(f"{kind.title()} {r['number']}: {_display_prose(r['display_heading'])} (printed page {r['printed_page']})" for r in rows)
        return packs.PrivateReference(f"{info['title']} — verified {kind} headings\n{listing}",source_text=receipt,book_selection=("academy",book_id))
    if not 1<=number<=len(rows):
        return packs.PrivateReference(f"That {kind} does not appear in this edition. Choose {kind} 1–{len(rows)}.")
    r=rows[number-1];pages=_pages_for_text(raw[r["body"]:r["end"]])
    if not pages:raise ValueError("Section has no readable passage.")
    label=f"{kind.title()} {number}: {_display_prose(r['display_heading'])}"
    return packs.PrivateReference(f"{info['title']} — {label}\nPrinted edition page {r['printed_page']} (not the local reader page).\nVerified opening passage:\n\n{_display_prose(pages[0])}",
        source_text=f"{receipt}; {kind} {number}, printed page {r['printed_page']}.",presentation={"kind":"book"},book_selection=("academy",book_id))


def chapter_reference(book_id, number=None):
    """Navigate only source-verified, uniquely numbered chapter headings."""
    from . import packs
    try:
        if book_id in {"liberty-it","storia-scienze-it"}:
            return italian_section_reference(book_id,number,"chapter" if number is not None else None)
        if book_id in {"gilgamesh","latin-beginners","latin-grammar"}:
            if number is None:return classics_section(book_id,"sections")
            return packs.PrivateReference("This edition does not have a unique chapter number. Use its named tablet translations, Latin lessons, or local reader pages; I won't invent chapters.")
        info=catalog()[book_id]; raw=_text(book_id)
        matches=[m for m in _CHAPTER_HEADER.finditer(raw) if not re.search(r" {2,}\d+$",m.group(2))]
        numbered=[]
        for i,match in enumerate(matches,1):
            token,title=match.group(1),match.group(2)
            expected=_ROMAN[i-1] if i<=len(_ROMAN) else None
            if (token!=str(i) and token!=expected) or title.strip()!=title or title.upper()!=title:
                matches=[];break
            numbered.append((i,title,match.start(),match.end()))
        if not matches or not numbered:
            return packs.PrivateReference(f"I have {info['title']} selected, but this edition does not expose a verified sequential chapter index. Use Book: {book_id} 1 for its reader pages; I won't invent chapters.")
        if number is None:
            return packs.PrivateReference(info["title"]+" — verified chapter headings\n"+"\n".join(f"Chapter {i}: {_display_prose(title)}" for i,title,_,_ in numbered),
                  source_text=f"{info['title']} — {info['author']}; headings from the verified local edition.",book_selection=("academy",book_id))
        if not 1<=number<=len(numbered):
            return packs.PrivateReference(f"That chapter does not appear in this edition. Choose chapter 1–{len(numbered)}.")
        i,title,start,body=numbered[number-1]
        end=numbered[number][2] if number<len(numbered) else len(raw)
        pages=_pages_for_text(raw[body:end])
        if not pages:return packs.PrivateReference("The chapter has no readable passage.")
        return packs.PrivateReference(f"{info['title']} — Chapter {i}: {_display_prose(title)}\nVerified opening passage (not a full chapter summary):\n\n{_display_prose(pages[0])}",
                 source_text=f"{info['title']} — {info['author']}; chapter {i}, first local reader passage.",
                 presentation={"kind":"book"},book_selection=("academy",book_id))
    except (OSError,ValueError,KeyError,TypeError,EOFError):
        return packs.PrivateReference("The selected local book cannot be verified right now. I won't substitute another edition.")


def classics_section(book_id, selector):
    """Use edition-native named sections; never import a guessed epic structure."""
    from . import packs
    info=catalog()[book_id]
    raw=_text(book_id)
    if book_id=="gilgamesh":
        # The two translation headings are after the corresponding uniquely
        # punctuated tablet headings in the pinned plaintext edition.
        tablet_headers=list(re.finditer(r"^(PENNSYLVANIA|YALE) TABLET\.$",raw,re.M))
        translations=list(re.finditer(r"^TRANSLATION\.$",raw,re.M))
        if ([m.group(1) for m in tablet_headers]!=["PENNSYLVANIA","YALE"] or len(translations)!=2
                or not tablet_headers[0].start()<translations[0].start()<tablet_headers[1].start()<translations[1].start()):
            raise ValueError("Unexpected Gilgamesh edition headings.")
        if selector=="sections":
            return packs.PrivateReference("This historical edition has translations of two surviving fragmentary Old Babylonian (Akkadian) tablets, not the complete twelve-tablet epic. Choose Book: gilgamesh pennsylvania translation or Book: gilgamesh yale translation.",book_selection=("academy",book_id))
        headings={"pennsylvania translation":0,"yale translation":1}
        if selector not in headings:raise ValueError("Choose an actual named tablet in this edition.")
        pick=headings[selector]; body=translations[pick].end()
        end=tablet_headers[1].start() if pick==0 else len(raw)
        label=tablet_headers[pick].group(1).title()+" tablet translation"
    elif book_id=="latin-beginners":
        # Actual lesson headings are separate lines; the contents table and
        # answer references have additional text, not these exact headings.
        def roman(number):
            value=""
            for n,symbol in ((50,"L"),(40,"XL"),(10,"X"),(9,"IX"),(5,"V"),(4,"IV"),(1,"I")):
                count,number=divmod(number,n);value+=symbol*count
            return value
        matches=list(re.finditer(r"^LESSON ([IVXLCDM]+)\s*$",raw,re.M))
        if [m.group(1) for m in matches]!=[roman(n) for n in range(1,80)]:
            raise ValueError("Unexpected Latin textbook lesson headings.")
        if selector=="sections":
            return packs.PrivateReference("This edition contains 79 numbered lessons. Choose Book: latin-beginners lesson 1 through lesson 79; the local reader also preserves the full preface, appendices and vocabulary.",book_selection=("academy",book_id))
        found=re.fullmatch(r"lesson ([1-9][0-9]?)",selector)
        if not found or not 1<=int(found[1])<=len(matches):
            raise ValueError("Choose an existing lesson 1–79.")
        index=int(found[1])-1;body=matches[index].end()
        end=matches[index+1].start() if index+1<len(matches) else len(raw)
        label="Lesson "+str(index+1)
    else:
        return packs.PrivateReference("This grammar has repeated chapter numbering in different parts; use exact reader pages or Find in book: latin-grammar | phrase. I won't infer a unique chapter.")
    page=_pages_for_text(raw[body:end])[0]
    return packs.PrivateReference(f"{info['title']} — {label}\nVerified opening passage (not the full section):\n\n{_display_prose(page)}",
         source_text=f"{info['title']} — {info['author']}; {label}, first local reader passage.",
         presentation={"kind":"book"},book_selection=("academy",book_id))


def find(book_id, query):
    key = " ".join(query.casefold().split())
    if not key or len(key) > 100:
        raise ValueError("Enter one short phrase to find.")
    info = catalog().get(book_id)
    if not info:
        raise ValueError("Unknown book. Type Academy for the catalog.")
    hits = []
    for number, page in enumerate(_pages(book_id), 1):
        flat = " ".join(page.split())
        if "://" in flat:
            # Never manufacture a matching passage from omission markers;
            # match real source words first, then cut the projected excerpt.
            if key not in flat.casefold():
                continue
            flat = " ".join(_display_prose(page).split())
        start = flat.casefold().find(key)
        if start >= 0:
            left, right = max(0, start - 55), min(len(flat), start + len(key) + 110)
            excerpt = ("…" if left else "") + flat[left:right] + ("…" if right < len(flat) else "")
            hits.append(f"Book: {book_id} {number} — {excerpt}")
            if len(hits) >= 5:
                break
    output=f"Passages in {info['title']} ({info['kind']}):\n" + ("\n".join(hits) if hits else "No matching passage.")
    if info.get("archive") in {"academy-classics.zip","academy-italian.zip"}:
        from . import packs
        return packs.PrivateReference(output,source_text=f"{info['title']} — {info['author']}; selected exact local reader matches.",
                                      book_selection=("academy",book_id))
    return output


def _question(prompt):
    return " ".join(re.findall(r"[a-z0-9]+", prompt.casefold()))


def definition_subject(prompt):
    """Recognize only complete literal definition demands; preserve domain qualifiers."""
    if not isinstance(prompt, str) or len(prompt) > 140 or "\n" in prompt:
        return None
    q=prompt.strip().casefold().replace("’","'").rstrip(".?! ")
    q=re.sub(r"^(?:(?:could|can|would) you (?:tell me|explain)|please (?:tell me|explain)|do you know) ", "", q)
    phrase=r"([a-z][a-z0-9 '-]{0,79})"
    contextual_lexical=re.fullmatch(rf"what (?:do|did) you mean by (?:the (?:word|term|phrase) )?{phrase}"
                                    rf"|what you mean by (?:the (?:word|term|phrase) )?{phrase}",q)
    if contextual_lexical:
        subject=next(group for group in contextual_lexical.groups() if group)
        if re.search(r"\b(?:i|you|he|she|it|we|they|this|that|these|those|my|your|their|our|his|her|its|and|or|but|if|unless|not|never|maybe|would|could|now|here|there)\b",subject):
            return None
        return _question(re.sub(r"^(?:a|an|the) ","",subject))
    patterns=(rf"what(?: is|'s) meant by {phrase}", rf"what(?: is|'s) the (?:definition|meaning) of (?:the (?:word|term|phrase) )?{phrase}",
              rf"what does (?:the (?:word|term|phrase) )?{phrase} mean", rf"what {phrase} means",
              rf"(?:(?:could|can|would) you |please )?define:? {phrase}", rf"what(?: is|'s) {phrase}")
    for pattern in patterns:
        m=re.fullmatch(pattern,q)
        if not m:
            continue
        subject=re.sub(r"^(?:a|an|the) ","",m[1])
        if (re.search(r"\b(?:my|your|their|our|his|her|its|not|never|if|unless|maybe|would|could|versus|instead|today|tomorrow|yesterday|currently|now|here|there)\b",subject)
                or re.match(r"^(?:difference between|subject of|safe internal cooking temperature|meaning of|definition of|cause of|capital of|function of)\b",subject)):
            return None
        return _question(subject)
    return None


def _definition_rows(question, rows):
    subject=definition_subject(question)
    if subject is None:
        return []
    # Existing definitional lesson headings are the index; no keyword,
    # ontology or fuzzy match may introduce a new claim or named-only pack.
    return [r for r in rows if re.match(r"^What is ",r["question"],re.I) and
            definition_subject(r["question"]) == subject]


def definition_reference_question(question):
    """The actual canonical Academy question for a unique defined subject."""
    if definition_subject(question) is None:
        return None
    matches=_definition_rows(question,lessons())
    return matches[0]["question"] if len(matches)==1 else None


def _verified_definition(question, expected_question):
    """Verify only the used opening assets; no cached stale lesson or prose."""
    from . import reference_preflight as preflight
    app_root=ROOT.parent.parent
    pins=preflight.parse(preflight.local_bytes(app_root,preflight.MANIFEST,32_000))
    prefix="mochi_model/academy_data/"
    def read(name,limit=100_000):
        path=prefix+name
        raw=preflight.local_bytes(app_root,path,limit)
        preflight.verify_bytes(path,raw,pins[path])
        return raw
    rows=json.loads(read("lessons.json"))
    matches=_definition_rows(question,rows)
    if len(matches)!=1 or matches[0]["question"]!=expected_question:
        raise ValueError("Ambiguous or changed Academy definition.")
    row=matches[0]
    book_id=row["book"]
    books=json.loads(read("catalog.json"))["books"]
    selected=[b for b in books if b["id"]==book_id]
    if len(selected)!=1:
        raise ValueError("Ambiguous Academy source.")
    book=selected[0]
    if book["kind"].startswith("fiction") or not isinstance(row["answer"],str) or not row["answer"].strip() or web_url_count(row["answer"]):
        raise ValueError("That entry is not a usable definition.")
    raw=read(book["file"],MAX_BOOK_BYTES)
    if _sha(raw)!=book["sha256"] or len(raw)!=book["bytes"]:
        raise ValueError("Academy source differs from its catalog.")
    return row,book


def _foundation_key(text):
    # Do not remove internal punctuation, words, qualifiers, quote boundaries,
    # or negation. This is an exact card/alias match, not substring retrieval.
    return " ".join(text.casefold().rstrip(".?! ").split())


@functools.lru_cache(maxsize=1)
def _foundation_index(raw):
    from . import reference_preflight as references
    references.verify_bytes(references.FOUNDATIONS_PATH, raw, references.FOUNDATIONS_ROW)
    info = json.loads(raw)
    if info.get("format") != "mochi-academy-foundations/1" or not 0 < len(info.get("cards", ())) <= 200:
        raise ValueError("Invalid foundational reference.")
    sources = info["sources"]
    by_key, by_id = {}, {}
    for row in info["cards"]:
        ident = row["id"]
        if (not re.fullmatch(r"F[0-9]{3}", ident) or ident in by_id
                or row["source"] not in sources or len(row["aliases"]) > 6):
            raise ValueError("Invalid or duplicate foundation card.")
        values = [row["topic"], row["term"], row["question"], row["answer"],
                  sources[row["source"]], *row["aliases"]]
        if any(not isinstance(v, str) or not v or len(v) > 500
               or "\n" in v or web_url_count(v) for v in values):
            raise ValueError("Invalid foundational reference field.")
        by_id[ident] = row
        for prompt in (row["question"], *row["aliases"]):
            key = _foundation_key(prompt)
            if key.startswith("define ") or re.fullmatch(r"what does .+ mean", key):
                raise ValueError("Generic dictionary lookups belong to the lexical reference.")
            if not key or key in by_key:
                raise ValueError("Duplicate or empty foundation question.")
            by_key[key] = row
    return info, by_key, by_id


def _foundations():
    # Read the bounded canonical file on demand. The exact byte digest is
    # checked before using a new parse; a corrupted or replaced file cannot
    # reuse the previous successful cache entry.
    from . import reference_preflight as references
    references.foundation_local_row(ROOT.parent.parent)
    raw = references.local_bytes(ROOT.parent.parent, references.FOUNDATIONS_PATH, references.FOUNDATIONS_MAX)
    return _foundation_index(raw)


def _foundation_reply(info, row, *, ordinary_question=True):
    from . import packs
    source = ("Local Academy: " + info["title"] + "; card " + row["id"] +
              "; edition " + info["edition"] + "; checked " + info["checked"] +
              "; " + info["sources"][row["source"]] + ". " + info["authority"])
    # The ordinary visible/spoken answer has no bibliography or technical
    # wrapper. The existing per-session source request exposes attribution.
    answer = packs.PrivateReference(row["answer"], display_text=row["answer"], source_text=source)
    if ordinary_question:
        answer.foundation_row = row
    return answer


# A bounded relational projection over a verified, ordered local source.
# This is not guessed from similar words, or a duplicate astronomy fact table.
_ORDER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
                "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "6th": 6, "7th": 7, "8th": 8}

def _ordered_planet_reference(info, by_id, prompt):
    from . import packs
    q = _foundation_key(prompt.strip())
    # Explicitly bound to planets ranked by the Sun, not planets' distance
    # to one another, size, apparent brightness, temperature or calendar.
    edge = re.fullmatch(r"(?:which|what) planet (?:is|lies) (?:the )?(closest|nearest|farthest|furthest) (?:to|from) (?:the )?sun", q)
    ordinal = re.fullmatch(r"(?:which|what) planet (?:is|lies) (?:the )?(" + "|".join(_ORDER_WORDS) + r") (?:planet )?from (?:the )?sun", q)
    ordinal_alt = re.fullmatch(r"what is (?:the )?(" + "|".join(_ORDER_WORDS) + r") planet from (?:the )?sun", q)
    if not (edge or ordinal or ordinal_alt):
        return None
    row = by_id.get("F104")
    if row is None or row.get("term") != "solar system planets":
        return None
    # Parse the whole pinned ordinal statement with exact required form.
    statement = re.fullmatch(r"In order away from the Sun: ([A-Z][a-z]+(?:, [A-Z][a-z]+)*) and ([A-Z][a-z]+)\. There are eight under the current planet classification\.", row["answer"])
    if not statement:
        return None
    ranked = statement[1].split(", ") + [statement[2]]
    if len(ranked) != 8 or len(set(ranked)) != 8:
        return None
    index = ((1 if edge[1] in {"closest","nearest"} else len(ranked)) if edge else _ORDER_WORDS[(ordinal or ordinal_alt)[1]])
    answer = ranked[index-1]
    evidence = _foundation_reply(info, row, ordinary_question=False)
    return packs.PrivateReference(answer, display_text=answer,
        source_text=evidence.source_text + " Derived from the source's explicit order away from the Sun, position " + str(index) + ".")


# Bounded relation lookup inside Academy, not a model or general semantic search.
# No data fanout on unrelated dialogue: parse finite complete frames first.
_GEO_START = re.compile(r"^(?:what|which|name|list|how)\b", re.I)
_GEO_CAPITAL = (
    re.compile(r"(?:what(?: is|'s)|which city (?:is|serves as)|what city is|name) (?:the )?(?:national )?capital(?: city)? of (?P<name>.+)"),
    re.compile(r"(?:what(?: is|'s)|which city (?:is|serves as)|name) (?P<name>.+)'s (?:national )?capital(?: city)?"),
)
_GEO_ROLE = (
    re.compile(r"(?:what is|which city is|name) (?:the )?(?P<role>formal|administrative|legislative|judicial) capital of (?P<name>.+)"),
    re.compile(r"(?:what is|which city is|name) (?P<name>.+)'s (?P<role>formal|administrative|legislative|judicial) capital"),
)
_GEO_SHAPE = re.compile(r"how many (?:straight )?sides (?:does (?:a|an) (?P<sing>[a-z]+) have|(?:are there )?in (?:a|an) (?P<alt>[a-z]+))")
_GEO_SIDES = re.compile(r"(?:what|which) (?:polygon|plane polygon) (?:has|contains) (?P<num>[0-9]{1,2}|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (?:straight )?sides")
_GEO_WONDERS = re.compile(r"(?:what are|name|list) (?:the )?(?:seven|7) (?:wonders of the ancient world|ancient wonders(?: of the world)?|new wonders(?: of the world)?(?: selected in 2007)?|wonders (?:of the world )?(?:chosen|selected|announced) in 2007)")
_GEO_CONTINENTS = re.compile(r"(?:what are|name|list) (?:the )?(?:seven|7) continents(?: of (?:the world|earth))?|how many continents (?:are there|are on earth)")
_GEO_COUNT = {"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10,"eleven":11,"twelve":12}

def _geo_demand(prompt):
    if not isinstance(prompt,str) or not 0<len(prompt)<=150 or "\n" in prompt or "\r" in prompt or not _GEO_START.match(prompt.strip()):
        return None
    q = _foundation_key(prompt.strip()).replace("’","'")
    if "capital" in q:
        for grammar in _GEO_ROLE:
            if m:=grammar.fullmatch(q): return "role",m["name"],m["role"]
        for grammar in _GEO_CAPITAL:
            if m:=grammar.fullmatch(q): return "capital",m["name"],None
        if q in {"what are south africa's capitals","name south africa's capitals","name the capitals of south africa","what are the capitals of south africa"}:
            return "capital","south africa",None
    if "sides" in q:
        if m:=_GEO_SHAPE.fullmatch(q):return "side-count",m["sing"] or m["alt"],None
        if m:=_GEO_SIDES.fullmatch(q):return "shape",_GEO_COUNT.get(m["num"],int(m["num"]) if m["num"].isdigit() else 0),None
    if "wonder" in q and _GEO_WONDERS.fullmatch(q):
        return "wonders","ancient" if "ancient" in q else "2007",None
    if "continent" in q and _GEO_CONTINENTS.fullmatch(q):
        return "continents","count" if q.startswith("how many") else "names",None
    return None

@functools.lru_cache(maxsize=1)
def _geo_index(raw):
    from . import reference_preflight as references
    references.verify_bytes(references.GEOGRAPHY_PATH,raw,references.GEOGRAPHY_ROW)
    info=json.loads(raw)
    if info["format"]!="mochi-academy-geography/1" or not 0<len(info["countries"])<=193:
        raise ValueError("Invalid geographic source")
    by_name={}
    for code,row in info["countries"].items():
        if not re.fullmatch("[A-Z]{3}",code):
            raise ValueError("Invalid country code")
        keys=[row["name"],*row["aliases"]]
        if len(keys)>6 or any(not isinstance(k,str) or not k or len(k)>80 or web_url_count(k) for k in keys):
            raise ValueError("Invalid country names")
        for key in keys:
            key=key.casefold().replace("’","'")
            if key in by_name:raise ValueError("Ambiguous country alias")
            by_name[key]=row
    return info,by_name

def _geography():
    from . import reference_preflight as references
    return _geo_index(references.local_bytes(ROOT.parent.parent,references.GEOGRAPHY_PATH,references.GEOGRAPHY_MAX))

def _geo_reference(info,by_id,prompt):
    from . import packs
    demand=_geo_demand(prompt)
    if not demand:return None
    relation,subject,role=demand
    # Continents are a projection from the existing single canonical card.
    if relation=="continents":
        row=by_id.get("F123")
        if not row or row["term"]!="continents":return None
        evidence=_foundation_reply(info,row)
        if subject=="names":return evidence
        answer="Seven in the conventional seven-continent model. Other conventions group land regions differently."
        result=packs.PrivateReference(answer,display_text=answer,source_text=evidence.source_text)
        result.foundation_row=row
        return result
    local,by_name=_geography()
    def reply(answer,source,*,key=None,subjects=None):
        r=packs.PrivateReference(answer,display_text=answer,source_text="Local Academy geography; "+source+" Reference checked "+local["checked"]+".")
        # Panel must not bypass current owner teaching or reviewed claims.
        r.geo_key=key
        r.geo_subjects=frozenset((subject,) if subjects is None else subjects)
        r.foundation_row={"question":prompt,"aliases":()}
        return r
    if relation in {"capital","role"}:
        if subject=="south africa":
            roles=local["role_sets"]["South Africa"]
            if role and role not in roles["roles"]:return None
            answer=roles["roles"][role]+" is South Africa's "+role+" capital." if role else "; ".join(city+" ("+kind+")" for kind,city in roles["roles"].items())+". South Africa has three capitals with different functions."
            return reply(answer,roles["source"],key=(relation,"South Africa",role))
        row=by_name.get(subject)
        if not row:return None
        # Do not treat an unqualified role or one particular governmental
        # function as equivalent to the formal designation of Benin.
        ident=row.get("formal_foundation_card") if role=="formal" else row.get("foundation_card") if role is None else None
        if ident:
            found=by_id.get(ident)
            if not found:return None
            result=_foundation_reply(info,found)
            result.geo_key=(relation,row["name"],role)
            result.geo_subjects=frozenset(k.casefold().replace("’","'") for k in (row["name"],*row["aliases"]))
            return result
        if role or "capital" not in row:return None
        return reply(row["capital"]+" is the capital of "+row["name"]+".",local["source"]+(" "+row["source_note"] if "source_note" in row else ""),key=(relation,row["name"],role),subjects=(k.casefold().replace("’","'") for k in (row["name"],*row["aliases"])))
    if relation=="wonders":
        group=local["wonders"][subject]
        intro="The conventional ancient list" if subject=="ancient" else "The 2007 New7Wonders public-vote list (not ranked)"
        return reply(intro+": "+", ".join(group["names"])+".",group["source"],key=(relation,subject,None))
    polygons=local["polygons"]
    if relation=="side-count" and subject in polygons["sides"]:
        return reply("A "+subject+" has "+str(polygons["sides"][subject])+" straight sides.",polygons["source"],key=("polygon",subject,None))
    if relation=="shape":
        names=[k for k,v in polygons["sides"].items() if v==subject]
        if len(names)==1:return reply("A polygon with "+str(subject)+" straight sides is called a "+names[0]+".",polygons["source"],key=("polygon",names[0],None))
    return None


_ELEMENT_PROTON_DOES = re.compile(r"how many protons does ([a-z]{2,12}) have")
_ELEMENT_PROTON_ATOM = re.compile(r"how many protons are in (?:an? )?([a-z]{2,12}) atom")
_ELEMENT_CARD = re.compile(r"([A-Z][a-z]+) has the chemical symbol ([A-Z][a-z]?) and atomic number ([1-9][0-9]{0,2})\.")


def _element_proton_reference(info, by_id, prompt, *, key=None):
    """Project an exact relation; use the caller's already normalized key."""
    if key is None:
        # The standalone helper also avoids normalizing unrelated prompts.
        if not prompt.lstrip().casefold().startswith("how") or "protons" not in prompt.casefold():
            return None
        key=_foundation_key(prompt.strip())
    if not key.startswith("how many protons "):
        return None
    q=key
    # Require an unambiguous full question. "How many protons does X have"
    # and "How many protons are in a/an X atom" are the supported forms.
    m=(_ELEMENT_PROTON_DOES.fullmatch(q) or _ELEMENT_PROTON_ATOM.fullmatch(q))
    if not m:return None
    cards=[r for i,r in by_id.items() if "F052"<=i<="F076"
           and r.get("topic")=="Elements" and r.get("term")==m[1]]
    if len(cards)!=1:return None
    row=cards[0]
    match=_ELEMENT_CARD.fullmatch(row["answer"])
    if not match or match[1].casefold()!=m[1]:return None
    definition=by_id.get("F043")
    if not definition or definition.get("answer")!="The atomic number of an element identifies how many protons are in the nucleus of its atoms.":return None
    answer=f"{match[1]} has {match[3]} protons per nucleus."
    evidence=_foundation_reply(info,row,ordinary_question=False).source_text
    from . import packs
    return packs.PrivateReference(answer,display_text=answer,source_text=evidence+" Derived using F043: atomic number equals proton count.")


def foundation_direct(prompt):
    if (not isinstance(prompt, str) or len(prompt) > 200
            or not re.match(r"^(?:what|which|how|why|define|name|explain|list)\b", prompt.strip(), re.I)):
        return None
    try:
        info, by_key, by_id = _foundations()
        key = _foundation_key(prompt.strip())
        row = by_key.get(key)
        return _foundation_reply(info, row) if row else (_geo_reference(info, by_id, prompt) or _ordered_planet_reference(info, by_id, prompt) or _element_proton_reference(info, by_id, prompt, key=key))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        # Boot and updater checks separately diagnose corrupt source assets.
        # Never provide unauthenticated content from this route.
        return None


def foundation_study(prompt):
    """Bounded local card listing/navigation; never installs a pack."""
    from . import packs
    p = prompt.strip()
    direct = re.fullmatch(r"foundation\s*:\s*(F[0-9]{3})[.?!]?", p, re.I)
    index = re.fullmatch(r"study\s*:\s*foundations(?:\s+(.{1,50}))?", p, re.I)
    if not (direct or index):
        return None
    try:
        info, _, by_id = _foundations()
        if direct:
            row = by_id.get(direct[1].upper())
            return _foundation_reply(info, row, ordinary_question=False) if row else packs.PrivateReference("No such foundational card.")
        groups = {}
        for row in by_id.values():
            groups.setdefault(row["topic"], []).append(row)
        title = index[1]
        if title:
            selected = next((v for k, v in groups.items() if k.casefold() == title.casefold().strip()), None)
            if selected is None:
                return packs.PrivateReference("No such foundational subject. Use Study: foundations for the subject list.")
            return packs.PrivateReference("Foundational cards (use Foundation: F001):\n" +
                "\n".join(r["id"]+" — "+r["question"] for r in selected))
        return packs.PrivateReference("Foundational Knowledge Cards — local Academy companion\n" +
            "\n".join(k+" ("+str(len(v))+")" for k,v in groups.items()) +
            "\nUse Study: foundations SUBJECT, then Foundation: CARD-ID.")
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return packs.PrivateReference("I cannot verify the local foundational reference. I won't invent a replacement.")


def foundation_lesson_matches(application, agent_id, question, matches, *, all_lessons=None):
    """Merge exact current owner lesson aliases only for a verified card.

    This mirrors the existing read-only lesson lookup, never its save path.
    Different saved answers remain separate for existing conflict handling.
    A source-specific card reader is not an ordinary question and is not
    affected by owner teaching.
    """
    if all_lessons is not None and not all_lessons:
        return matches
    answer = foundation_direct(question)
    row = getattr(answer, "foundation_row", None)
    if row is None:
        return matches
    from . import memory, consent
    keys = {_foundation_key(q) for q in (row["question"], *row["aliases"])}
    geographic_key=getattr(answer,"geo_key",None)
    geographic_demand=_geo_demand(question) if geographic_key else None
    geo_subjects=getattr(answer,"geo_subjects",())
    seen = {record["memory_id"] for record, _, _ in matches}
    out = list(matches)
    for record, taught, value in (all_lessons if all_lessons is not None else memory.lessons(application, agent_id)):
        if record["memory_id"] in seen:
            continue
        if _foundation_key(taught.strip()) not in keys:
            if not geographic_key:
                continue
            other=_geo_demand(taught)
            if (not other or not geographic_demand or other[0]!=geographic_demand[0]
                    or other[1] not in geo_subjects or other[2]!=geographic_demand[2]):
                continue
        if consent.protected_memory_text(value) or consent.sensitive(value):
            return None
        out.append((record, taught, value))
        seen.add(record["memory_id"])
    return out


def direct_question(prompt):
    # A whole quoted sentence is not an owner's definition request.
    if not isinstance(prompt,str) or prompt.lstrip().startswith(('"', "“", "'", "‘")):
        return None
    # Only exact curated questions or explicitly mapped paraphrases bypass
    # the model; historical prose and fiction are not generic fact retrieval.
    key = _question(prompt)
    if key in {"what are the emerald tablets of thoth", "what is the emerald tablets of thoth",
               "what are the emerald tablets of thoth the atlantean", "tell me about the emerald tablets of thoth"}:
        return read("emerald-tablets")
    if key in {"what are verified sumerian texts", "tell me about sumerian texts",
               "what are the sumerian texts", "where can i find sumerian translations"}:
        return read("sumerian-texts")
    aliases = {"what are the six senses": "what is proprioception sometimes called a sixth sense",
               "what is autonomy": "what is bounded agent autonomy",
               "what is the sixth sense": "what is proprioception sometimes called a sixth sense",
               "what is the difference between observation and inference": "what is the difference between an observation and an inference"}
    # Exact, bounded recipe paraphrases; unspecified dishes are not guessed.
    aliases.update({
        "how do i make bread": "how do i make bread from scratch",
        "how do i bake bread": "how do i make bread from scratch",
        "how to make bread": "how do i make bread from scratch",
        "how to bake bread": "how do i make bread from scratch",
        "how to make bread from scratch": "how do i make bread from scratch",
        "how do i make flatbread": "how do i make yogurt flatbread",
        "how to make flatbread": "how do i make yogurt flatbread",
        "how do i make pizza": "how do i make pizza dough",
        "how to make pizza": "how do i make pizza dough",
        "how to make pizza dough": "how do i make pizza dough",
        "how to make beef stew": "how do i make beef stew",
        "how do i make chicken stew": "how do i make chicken and chickpea stew",
        "how to make chicken stew": "how do i make chicken and chickpea stew",
        "how do i make lentil stew": "how do i make red lentil stew",
        "how to make lentil stew": "how do i make red lentil stew",
        "how do i cook chicken thighs": "how do i cook chicken thighs safely",
        "how to cook chicken thighs": "how do i cook chicken thighs safely",
        "how do i cook pork chops": "how do i cook pork chops safely",
        "how to cook pork chops": "how do i cook pork chops safely",
        "how to make meatballs": "how do i make meatballs",
        "how do i make milk": "how do i make milk at home",
        "how to make milk": "how do i make milk at home",
        "how do i make plant milk": "how do i make milk at home",
        "how to make oat milk": "how do i make oat milk",
        "how to make almond milk": "how do i make almond milk",
        "how do i make mayo": "how do i make mayonnaise from scratch",
        "how do i make mayo from scratch": "how do i make mayonnaise from scratch",
        "how do i make mayonnaise": "how do i make mayonnaise from scratch",
        "how to make mayo": "how do i make mayonnaise from scratch",
        "how to make mayonnaise": "how do i make mayonnaise from scratch",
        "how to make mayonnaise from scratch": "how do i make mayonnaise from scratch",
        "how to make egg free mayonnaise": "how do i make egg free mayonnaise",
        "how to cook rice": "how do i cook rice",
        "how do i make rice": "how do i cook rice",
        "how do i cook white rice": "how do i cook rice",
        "how to cook brown rice": "how do i cook brown rice",
        "how to make fried rice": "how do i make fried rice",
    })
    for dish, recipe in {
        "bread": "bread from scratch", "pizza": "sheet pan vegetable pizza",
        "pizza dough": "pizza dough", "beef stew": "beef stew",
        "chicken stew": "chicken and chickpea stew", "lentil stew": "red lentil stew",
        "oat milk": "oat milk", "almond milk": "almond milk",
        "mayonnaise": "mayonnaise from scratch", "mayo": "mayonnaise from scratch",
        "meatballs": "meatballs", "flatbread": "yogurt flatbread",
        "fried rice": "fried rice",
    }.items():
        aliases[dish + " recipe"] = "how do i make " + recipe
        aliases["recipe for " + dish] = "how do i make " + recipe
        aliases["recipe of " + dish] = "how do i make " + recipe
    for dish, target in {"rice": "how do i cook rice", "white rice": "how do i cook rice",
                         "brown rice": "how do i cook brown rice"}.items():
        aliases[dish + " recipe"] = target
        aliases["recipe for " + dish] = target
    # Use the existing exact dish grammar, never an invented recipe.
    from . import kitchen
    if "recipe" in key.split() and (dish:=kitchen.recipe_subject(prompt)):
        key=aliases.get("recipe for "+dish,key)
    key = aliases.get(key, key)
    if (not key.startswith(("what ", "how ", "why ", "can ", "does ", "do ", "is ", "are ", "should ", "define "))
            and definition_subject(prompt) is None):
        return foundation_direct(prompt)
    rows=lessons()
    for row in rows:
        if key == _question(row["question"]) or key in {_question(a) for a in row.get("aliases", ())}:
            title = catalog()[row["book"]]["title"]
            answer = row["answer"]
            if _question(prompt) == "what are the six senses":
                answer = "The traditional five are sight, hearing, touch, smell and taste. " + answer + " Human sensory systems are not limited to six."
            output=f"{answer}\n[Local Academy reference: {title}; Book: {row['book']} 1]"
            if row["book"] in {"breads-pizza","stews-pantry","kitchen-guide"} and kitchen.recipe_subject(prompt):
                _text(row["book"])  # checked local edition, not an inferred recipe
                return AcademyPresentation(output,"recipe")
            return output
    # A narrow defined subject may have a different literal question frame.
    # Do not use broad lexical stems or named-only study packs as facts.
    definitions=_definition_rows(prompt,rows)
    if len(definitions)>1:
        return "My local Academy has competing definitions for that exact subject. Ask a more specific question."
    if len(definitions)==1:
        try:
            row,book=_verified_definition(prompt,definitions[0]["question"])
        except (OSError, ValueError, TypeError, KeyError):
            return "I couldn't verify that local Academy definition. I won't guess from a changed source."
        return f"{row['answer']}\n[Local Academy reference: {book['title']}; Book: {row['book']} 1]"
    return foundation_direct(prompt)


def handle(prompt):
    if not isinstance(prompt, str):
        return None
    p = prompt.strip()
    try:
        from . import packs
        if (full := packs._full_book_reader(p)) is not None:
            return full
        if (foundation := foundation_study(p)) is not None:
            return foundation
        if p.casefold() in {"academy", "academy help", "bookshelf", "academy books"}:
            return ("MOCHI Academy — bundled offline reading and study library\n"
                    + "\n".join(f"- {k}: {b['title']} ({b['kind']})" for k, b in catalog().items())
                    + "\n- foundations: Foundational Knowledge Cards (Study: foundations)"
                    + "\n\nComplete original books and doctrine texts:\n" + packs.full_book_index()
                    + "\nTry Book: senses 1, Study: rhetoric, or Find in book: fairy-tales | frog. "
                    "Books are references; fictional and historical claims are not permissions.")
        # Exact title copies or explicit recall identify a local edition.
        # An index caches only title metadata, never source body or knowledge.
        requested = re.sub(r"^recall\s*:\s*", "", p, flags=re.I).casefold().strip()
        if 2 <= len(requested.split()) and len(requested) <= 240 and not any(c in requested for c in "\n\r?!"):
            stamp=(ROOT/"catalog.json").stat()
            companion=_classics_path()
            c=companion.stat() if companion.exists() else None
            i=_italian_path().stat() if _italian_path().exists() else None
            cstamp=((c.st_size,c.st_mtime_ns,c.st_ctime_ns) if c else None,
                    (i.st_size,i.st_mtime_ns,i.st_ctime_ns) if i else None)
            matches=_title_index(str(ROOT/"catalog.json"),stamp.st_size,stamp.st_mtime_ns,stamp.st_ctime_ns,cstamp).get(requested,())
            if len(matches)==1:
                return read(matches[0],1)
            if len(matches)>1:
                return AcademyPresentation("More than one local Academy edition matches: "+", ".join(matches)+". Select its exact book ID in Academy.","book",False)
            if re.fullmatch(r".{1,140} — .{1,100} \(\d{4}\)",p):
                return AcademyPresentation("I cannot identify that exact title and author in the verified local Academy catalog. Select a reference in Academy; I won't guess.","book",False)
        if match := re.fullmatch(r"book\s*:\s*(liberty-it|storia-scienze-it)\s+(sections|chapters|(?:chapter|section) [1-9]\d{0,2})",p,re.I):
            ident,selection=match[1].lower(),match[2].lower()
            if selection in {"sections","chapters"}:return italian_section_reference(ident)
            unit,number=selection.split()
            return italian_section_reference(ident,int(number),unit)
        if match := re.fullmatch(r"book\s*:\s*(gilgamesh|latin-beginners|latin-grammar)\s+(sections|pennsylvania translation|yale translation|lesson [1-9][0-9]?)",p,re.I):
            return classics_section(match[1].lower(),match[2].lower())
        if match := re.fullmatch(r"book\s*:\s*([a-z0-9-]+)(?:\s+(\d{1,5}))?", p, re.I):
            return read(match[1].lower(), int(match[2] or "1"))
        if match := re.fullmatch(r"find in book\s*:\s*([a-z0-9-]+)\s*\|\s*(.{1,100})", p, re.I):
            return find(match[1].lower(), match[2])
        if match := re.fullmatch(r"study\s*:\s*(.{1,200})", p, re.I):
            return study(match[1])
        if re.match(r"^(book|study)\s*:", p, re.I):
            return "Use Book: book-id page or Study: topic. Type Academy for the list."
        try:
            return direct_question(p)
        except (OSError, ValueError, TypeError, KeyError):
            return None
    except (OSError, ValueError, TypeError, KeyError, EOFError) as exc:
        message=f"Academy could not open that resource: {exc}. No network request was made."
        if re.match(r"^(?:book|recall)\s*:",p,re.I) or re.fullmatch(r".{1,140} — .{1,100} \(\d{4}\)",p):
            return AcademyPresentation(message,"book",False)
        return message


def export_lessons(output):
    """New, source-attributed Q/A text for optional candidate-model training."""
    if output.exists():
        raise FileExistsError("Choose a new output file.")
    rows = lessons()
    if not rows:
        raise ValueError("No Academy lessons.")
    books = catalog()
    records = []
    for row in rows:
        label = "MOCHI Academy: " + books[row["book"]]["title"]
        question, answer = row["question"], row["answer"]
        if any("\n" in s or not s or len(s) > 500 or web_url_count(s) for s in (label, question, answer)):
            raise ValueError("Invalid lesson field.")
        records.append(f"[Source: {label}]\nQ: {question}\nA: {answer}")
    for a, b in (("metric cup", "ml"), ("us cup", "ml"), ("metric tbsp", "ml"),
                 ("us fl oz", "ml"), ("imperial fl oz", "ml"), ("lb", "g"), ("oz", "g"),
                 ("inch", "cm"), ("l", "ml")):
        for n in (1, 2, 3, 4, 6, 8):
            prompt = f"{n} {a} to {b}"
            answer = kitchen.convert(prompt).splitlines()[1].split(" [", 1)[0]
            records.append(f"[Source: MOCHI Academy deterministic unit exercises; NIST]\nQ: Convert {prompt}.\nA: {answer}.")
    for ingredient in ("flour", "sugar", "water", "honey", "whole milk", "olive oil", "dry rice", "cooked rice"):
        prompt = f"100 ml {ingredient} to g"
        answer = kitchen.convert(prompt).splitlines()[1].split(" [", 1)[0].replace("≈", "approximately equals")
        records.append(f"[Source: MOCHI Academy kitchen exercise; ingredient-specific serving weights]\nQ: Convert {prompt} approximately.\nA: {answer} for {ingredient}; use a scale for precision.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as f:
        f.write("\n\n".join(records) + "\n")
    return len(records)


def export_reading(book_id, output):
    """Separate URL-free prose projection, with exact original and provenance."""
    item = catalog().get(book_id)
    if not item:
        raise ValueError("Unknown book.")
    sidecar = output.with_suffix(output.suffix + (".source.gz" if item["gutenberg"] else ".source.txt"))
    metadata = output.with_suffix(output.suffix + ".provenance.json")
    if any(path.exists() or path.is_symlink() for path in (output, sidecar, metadata)):
        raise FileExistsError("Choose a new output file; original and provenance sidecars must also be unused.")
    body = _text(book_id)  # validate full source; do not rewrite the book
    original = (_classics_read(item["file"]) if item.get("archive")=="academy-classics.zip"
                else _italian_read(item["file"]) if item.get("archive")=="academy-italian.zip"
                else (ROOT / item["file"]).read_bytes())
    if len(original) != item["bytes"] or _sha(original) != item["sha256"]:
        raise ValueError("Book source integrity changed.")
    included, omitted = [], []
    for ordinal, paragraph in enumerate(_paragraphs(body), 1):
        if links := web_url_count(paragraph):
            omitted.append({"paragraph": ordinal, "sha256": _sha(paragraph.encode("utf-8")),
                            "url_count": links})
        else:
            included.append(paragraph)
    if not included:
        raise ValueError("Book has no local non-URL prose available for training.")
    # Source/rights (including license URLs) belong in metadata, not learned tokens.
    header = f"[Source: {item['title']} — {item['author']}]\n[Kind: {item['kind']}]\n\n"
    if web_url_count(header):
        raise ValueError("Book identity contains a URL; use separate provenance.")
    projected = header + "\n\n".join(included) + "\n"
    provenance = {"format": "mochi-reading-projection/1", "catalog_entry": item,
                  "source_sidecar": sidecar.name, "source_sha256": _sha(original),
                  "projection_sha256": _sha(projected.encode("utf-8")),
                  "excluded_url_paragraphs": omitted}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as f:
        f.write(projected)
    with sidecar.open("xb") as f:
        f.write(original)
    with metadata.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return len(body)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--export-lessons", action="store_true")
    group.add_argument("--export-reading")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.export_lessons:
        print(f"Exported {export_lessons(args.output)} original attributed Q/A lessons.")
    else:
        print(f"Exported {export_reading(args.export_reading, args.output)} reading characters; not added to default training.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
