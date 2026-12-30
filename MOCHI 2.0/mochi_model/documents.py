"""Files you add, kept as plain text in the data folder, so MOCHI can answer from them."""
import io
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
LAST = {}  # the passages each agent was last shown, for "tell me more"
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
    raise ValueError("I can read .txt, .md, .csv, .log, .docx and .pdf files.")


def add(application, name, raw):
    name = re.sub(r"[^\w .()-]", "_", str(name).replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[-80:]
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError("The file must be under 5 MB and not empty.")
    text = _extract(name, raw).strip()
    if not text:
        raise ValueError("I found no text in that file. Scanned pictures of pages don't work.")
    folder(application).mkdir(parents=True, exist_ok=True)
    (folder(application) / f"{name}.txt").write_text(text[:MAX_TEXT], encoding="utf-8")
    note = " Only the first part fit." if len(text) > MAX_TEXT else ""
    return f"I added {name}.{note} Ask me about it, or type 'documents' to see the list."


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


def follow(application, agent_id, message):
    """Passages for one turn. A follow-up with no subject of its own keeps the last ones."""
    found = passages(application, message)
    if found:
        LAST[agent_id] = found
    elif _words(message):  # a new subject, so the old passages no longer apply
        LAST.pop(agent_id, None)
    return LAST.get(agent_id, [])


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
        LAST.clear()
        return f"Removed {_title(files[number - 1])}."
    found = re.fullmatch(r"search documents:?\s+(.+)", command)
    if found:
        hits = passages(application, found.group(1))
        return "\n\n".join(f"{t}: {p}" for t, p in hits) or "Nothing in your documents matched."
    return None
