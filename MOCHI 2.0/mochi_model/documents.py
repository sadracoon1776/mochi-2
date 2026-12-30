"""Files you add, kept as plain text in the data folder, so MOCHI can answer from them."""
import io
import math
import os
import re
import subprocess
import sys
import tempfile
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
             "detail example another something anything thing".split())


def folder(application):
    return Path(application.runtime.registry_path).parent / "documents"


def saved(application):
    try:
        return sorted(folder(application).glob("*.txt"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return []


def _title(path):
    return path.name[:-4]


def _extract(name, raw):
    kind = Path(name).suffix.lower()
    if kind in (".txt", ".md", ".csv", ".log"):
        return raw.decode("utf-8-sig", errors="replace")
    if kind in (".html", ".htm"):
        from mochi.ingestion import extract_html_text
        return extract_html_text(raw.decode("utf-8-sig", errors="replace"))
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


def add(application, name, raw):
    name = re.sub(r"[^\w .()-]", "_", str(name).replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[-80:]
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError("The file must be under 5 MB and not empty.")
    text = _extract(name, raw).strip()
    if not text:
        raise ValueError("I found no text in that file. Scanned pictures of pages don't work.")
    folder(application).mkdir(parents=True, exist_ok=True)
    destination = folder(application) / f"{name}.txt"
    # A failed overwrite must leave the last complete document intact. The
    # temporary file is not indexed and lives on the same filesystem.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                         suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text[:MAX_TEXT])
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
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
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9']{3,}", text.lower()) if w not in COMMON}


def follow(application, agent_id, message, *, session_id=None):
    """Keep subjectless follow-ups only within their validated conversation."""
    found = passages(application, message)
    context = application.session_references(agent_id, session_id)
    if context is None:
        return found
    if found:
        context["documents"] = found
    elif _words(message):  # a new subject, so the old passages no longer apply
        context.pop("documents", None)
    return context.get("documents", [])


def passages(application, message, limit=3):
    """(title, passage) pairs that bear on the message, best first."""
    files = saved(application)
    asked = re.search(r"\b(?:summari[sz]e|summary of|what'?s in|what is in)\b.*?\b(?:document|file)s?\b ?(\d+)?",
                      message, re.I)
    if asked and files:
        number = int(asked.group(1) or len(files))
        if 1 <= number <= len(files):
            path = files[number - 1]
            return [(_title(path), p) for p in _parts(path.read_text(encoding="utf-8"))[:6]]
    wanted = _words(message)
    if not wanted:
        return []
    every = [(_title(f), p, _words(p)) for f in files for p in _parts(f.read_text(encoding="utf-8"))]
    seen = {w: sum(w in words for _, _, words in every) for w in wanted}
    scored = [(sum(math.log(1 + len(every) / seen[w]) for w in wanted & words), title, part)
              for title, part, words in every if wanted & words]
    scored.sort(key=lambda item: item[0], reverse=True)
    return [(title, part) for _, title, part in scored[:limit]]


def install_pdf():
    if os.environ.get("MOCHI_OFFLINE_LOCK", "").strip() == "1":
        raise ValueError("Offline lock is active; PDF setup downloads are disabled.")
    subprocess.run([sys.executable, "-m", "pip", "install", "pypdf==7.4.2"], check=True)


def handle(application, prompt):
    """Return a reply if this is a document command, otherwise None."""
    command = prompt.strip().lower().rstrip(".?! ")
    files = saved(application)
    if command in ("documents", "show documents", "my documents"):
        listing = "\n".join(f"{n}. {_title(f)}" for n, f in enumerate(files, 1))
        return listing or "No documents yet. Use the Add document button."
    found = re.fullmatch(r"remove document (\d{1,4})", command)
    if found:
        number = int(found.group(1))
        if not 1 <= number <= len(files):
            return "There's no document with that number. Type 'documents'."
        files[number - 1].unlink()
        application.clear_session_references("documents")
        return f"Removed {_title(files[number - 1])}."
    found = re.fullmatch(r"search documents:?\s+(.+)", command)
    if found:
        hits = passages(application, found.group(1))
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
            text = "\n".join(path.read_text(encoding="utf-8") for path in chosen)
        except (OSError, UnicodeError):
            return {"text": "I couldn't read the selected saved documents."}
        question = document[2].strip()
    elif pasted:
        text, question = pasted[1].strip(), pasted[2].strip()
        source = "pasted text"
        if re.match(r"analy[sz]e html\b", prompt, re.I):
            from mochi.ingestion import extract_html_text
            try:
                text = extract_html_text(text)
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
