"""Create a reproducible, clean MOCHI runtime source ZIP from a Git commit.

This is NOT the signed updater archive, and it does not install dependencies
or redistribute optional model assets. It never reads the working tree or
local run-time data.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
APP = "MOCHI 2.0/"
ROOT_FILES = {"Mochi-2 Interface.html", "README.md", "RELEASING.md",
              "MOCHI Voice Sample 1.mp4", "MOCHI Voice Sample 2.mp4", "OpenVoice-main/LICENSE"}
SHORTCUT_ICONS = frozenset({"icons/mochi.ico", "icons/run.ico", "icons/updater.ico"})
APP_FILES = {"MOCHI.bat", "UPDATE.bat", "bootstrap.py", "run.py", "update.py",
             "requirements.txt", "sources.txt"}
VENDOR_MODULES = {"__init__.py", "models.py", "commons.py", "attentions.py", "modules.py", "transforms.py"}
MODEL_EXCLUSIONS = {"tiny_llm.py", "train.py", "model/evaluate.py", "model/evaluate_app.py",
                    "model/latent_training.py", "build/mochi_tiny_v2.pt", "build/mochi_tiny_v2.json"}
DENIED_COMPONENTS = {"data", ".data", ".venv", "venv", "__pycache__", "backups", ".git",
                     "offline-kit", "tests"}
MAX_FILE = 64 * 1024 * 1024
FIXED_TIME = (2020, 1, 1, 0, 0, 0)
sys.path.insert(0, str(ROOT / "MOCHI 2.0"))
from mochi_model import reference_preflight as references
from mochi_model import packs


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def included(path: str) -> bool:
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or any(c.casefold() in DENIED_COMPONENTS or c.casefold().startswith(".mochi-") for c in p.parts):
        return False
    if path in ROOT_FILES:
        return True
    if path.startswith("OpenVoice-main/openvoice/"):
        return path.removeprefix("OpenVoice-main/openvoice/") in VENDOR_MODULES
    if not path.startswith(APP):
        return False
    rest = path.removeprefix(APP)
    if PurePosixPath(rest).suffix.casefold() == ".ico":
        return rest in SHORTCUT_ICONS
    if rest in APP_FILES:
        return True
    if rest.startswith("mochi/"):
        return rest.endswith(".py")
    if rest.startswith("mochi_model/"):
        name = rest.removeprefix("mochi_model/")
        return (name not in MODEL_EXCLUSIONS and not name.startswith(("model/evaluation/", "extension/"))
                and not any(part in DENIED_COMPONENTS for part in PurePosixPath(name).parts))
    if rest.startswith("packs/"):
        return rest.count("/") == 1 and rest.endswith(".zip")
    return False


# Explicit launch-time and user-facing dependencies. Generic source inclusion
# still carries other runtime modules, but a selected commit missing these
# must not produce an apparently complete source or personal offline kit.
REQUIRED_RUNTIME = frozenset({
    "Mochi-2 Interface.html",
    APP + "mochi/pathways.py",
    *(APP + name for name in APP_FILES | SHORTCUT_ICONS),
    *(APP + "mochi_model/" + name for name in (
        "bootstrap.py", "launch.py", "server.py", "interface.py", "background.py", "ollama_install.py",
        "background_launcher.py", "capabilities.py", "offline_bundle.py", "offline_install_manifest.json",
        "hud_i18n.js", "desktop.js", "bridge.js", "pats.js", "extras.js", "sakura.js", "layout.js",
        "speech.js", "portrait_poke.js", "translation_display.py", "passage_translation.py",
        "translation_provenance.py", "bilingual.py", "latin_reference.py",
        "cuneiform_lookup.py", "palette.json.zlib", "NotoSansCuneiform-Regular.otf", "NotoSansCuneiform-OFL.txt", "cuneiform-font-source.json", "cuneiform-source.md",
        "italian.py", "italian_everyday.py", "italian_mt.py", "sumerian_reference.py", "reference_preflight.py", "compositional_reference.py", "library_search.py", "infinity_execution.py", "infinity_skill_chain.py", "infinity_pathways.py",
        "build/mochi_tiny_v1.pt", "build/mochi_tiny_v1.json", "build/corpus.txt", "build/corpus_manifest.json",
        "input.txt", "grammar.txt", "mochi_chat.txt", "mochi_qa.txt",
    )),
})


def required_paths():
    return REQUIRED_RUNTIME | {APP + name for name in
        references.PATHS | {references.MANIFEST, references.TAXONOMY_PATH,
                            references.DATA_PACK_PATH, references.COOKBOOK_PACK_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.GEOGRAPHY_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH} | references.FOUNDATIONS_FILES}


def add(archive: zipfile.ZipFile, path: str, content: bytes) -> None:
    meta = zipfile.ZipInfo("MOCHI-export/" + path, FIXED_TIME)
    meta.compress_type = zipfile.ZIP_DEFLATED
    meta.external_attr = 0o100644 << 16
    archive.writestr(meta, content)


def original_book_archive(commit, archive_name):
    """Package only the canonical source bytes from the selected Git tree."""
    buf=io.BytesIO()
    records=packs.ORIGINAL_ARCHIVES[archive_name]
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
        # Preserve the original two musical documents' deterministic ordering.
        for ident,(filename,size,sha,_,_) in sorted(records.items(), key=lambda row: row[1]):
            source=git("show",commit+":"+packs.original_source_path(ident).as_posix())
            if len(source)!=size or hashlib.sha256(source).hexdigest()!=sha:
                raise ValueError("Original full-book source changed: "+filename)
            info=zipfile.ZipInfo(filename,FIXED_TIME)
            info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644 << 16
            z.writestr(info,source)
    raw=buf.getvalue()
    packs.verify_original_archive(raw, archive_name)
    return raw


def full_book_archive(commit):
    return original_book_archive(commit,packs.FULL_BOOK_ARCHIVE)


TRAINING_SOURCES=("input.txt","grammar.txt","mochi_chat.txt","mochi_qa.txt")
TRAINING_PREFIX=APP+"mochi_model/"


def training_inventory(read):
    """Validate the shipped prepared corpus and identify actual source editions.

    This checks byte provenance, not evidence that a model saw this material.
    A current source file can intentionally differ from the historical source
    manifest; export it with an explicit mismatch label rather than claiming
    that it is the recorded edition or rewriting the corpus.
    """
    raw=read(TRAINING_PREFIX+"build/corpus_manifest.json")
    if not 0<len(raw)<=2_000_000:
        raise ValueError("Training corpus manifest size is invalid.")
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError("Duplicate training manifest member.")
            result[key]=value
        return result
    manifest=json.loads(raw,object_pairs_hook=unique)
    if (not isinstance(manifest,dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] not in (1,2) or manifest.get("corpus_file")!="corpus.txt"
            or not isinstance(manifest.get("sources"),list) or manifest.get("missing_sources")!=[]):
        raise ValueError("Invalid or incomplete training corpus manifest.")
    corpus=read(TRAINING_PREFIX+"build/corpus.txt")
    canonical=corpus.replace(b"\r\n",b"\n")
    text=canonical.decode("utf-8")
    digest=hashlib.sha256(canonical).hexdigest()
    if (not corpus or len(corpus)>MAX_FILE or "\x00" in text or "\r" in text
            or manifest.get("corpus_sha256")!=digest or manifest.get("corpus_characters")!=len(text)
            or type(manifest.get("unique_paragraphs")) is not int or manifest["unique_paragraphs"]<=0):
        raise ValueError("Prepared training corpus differs from its manifest.")
    metadata_raw=read(TRAINING_PREFIX+"build/mochi_tiny_v1.json")
    if not 0<len(metadata_raw)<=100_000:
        raise ValueError("Bundled checkpoint metadata exceeds its limit.")
    metadata=json.loads(metadata_raw,object_pairs_hook=unique)
    # Mirrors the native startup check: the historical v1 checkpoint
    # recorded Windows CRLF bytes, the corpus manifest canonical LF.
    if (not isinstance(metadata,dict) or metadata.get("checkpoint")!="mochi_tiny_v1.pt"
            or metadata.get("corpus_sha256") not in
            {digest,hashlib.sha256(canonical.replace(b"\n",b"\r\n")).hexdigest()}):
        raise ValueError("Bundled checkpoint metadata differs from prepared corpus.")
    recorded={}
    for row in manifest["sources"]:
        if (not isinstance(row,dict) or row.get("name") not in TRAINING_SOURCES or row["name"] in recorded
                or type(row.get("bytes")) is not int or not 0<row["bytes"]<=MAX_FILE
                or not isinstance(row.get("sha256"),str) or not re.fullmatch(r"[0-9a-f]{64}",row["sha256"])):
            raise ValueError("Invalid or duplicate training source manifest entry.")
        recorded[row["name"]]=row
    if set(recorded)!=set(TRAINING_SOURCES):
        raise ValueError("Training source manifest omits a required source.")
    sources=[]
    for name in TRAINING_SOURCES:
        current=read(TRAINING_PREFIX+name)
        if not current or len(current)>MAX_FILE or b"\x00" in current:
            raise ValueError("Invalid required training source: "+name)
        current.decode("utf-8-sig")
        current_sha=hashlib.sha256(current).hexdigest()
        row=recorded[name]
        sources.append({"name":name,"bytes":len(current),"sha256":current_sha,
                        "recorded_bytes":row["bytes"],"recorded_sha256":row["sha256"],
                        "status":"manifest_matched" if (len(current),current_sha)==(row["bytes"],row["sha256"])
                                  else "current_edition_not_matched"})
    return {"corpus_sha256":digest,"corpus_characters":len(text),
            "corpus_newline_normalization":"CRLF to LF",
            "checkpoint_recorded_corpus_sha256":metadata["corpus_sha256"],"sources":sources,
            "matched_sources":sum(row["status"]=="manifest_matched" for row in sources),
            "weight_exposure_verified":False}


def export(ref: str, output: Path, source_sha: str | None) -> dict:
    commit = git("rev-parse", "--verify", ref + "^{commit}").decode().strip()
    tree = git("rev-parse", commit + "^{tree}").decode().strip()
    if source_sha and not re.fullmatch(r"[a-f0-9]{40}", source_sha):
        raise ValueError("Source commit must be a complete Git SHA.")
    if output.exists():
        raise FileExistsError(output)
    files = []
    for item in git("ls-tree", "-r", "-z", commit).split(b"\0"):
        if not item:
            continue
        info, raw_path = item.split(b"\t", 1)
        path = raw_path.decode("utf-8")
        if not included(path):
            continue
        mode, kind, sha = info.decode().split()
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise ValueError("Nonregular export entry: " + path)
        size = int(git("cat-file", "-s", sha).decode())
        if not 0 <= size <= MAX_FILE:
            raise ValueError("Export asset exceeds bound: " + path)
        files.append((path, sha, size))
    files.sort()
    by_path = {path: (sha, size) for path, sha, size in files}
    missing = required_paths() - set(by_path)
    if missing:
        raise ValueError("Selected commit lacks required runtime assets: " + ", ".join(sorted(missing)))
    training=training_inventory(lambda path:git("cat-file","blob",by_path[path][0]))
    rows = references.parse(git("cat-file", "blob", by_path[APP + references.MANIFEST][0]))
    for name, row in rows.items():
        references.verify_bytes(name, git("cat-file", "blob", by_path[APP + name][0]), row)
    references.verify_bytes(references.TAXONOMY_PATH, git("cat-file", "blob", by_path[APP + references.TAXONOMY_PATH][0]), references.TAXONOMY_ROW)
    references.verify_bytes(references.DATA_PACK_PATH, git("cat-file", "blob", by_path[APP + references.DATA_PACK_PATH][0]), references.DATA_PACK_ROW)
    references.verify_bytes(references.COOKBOOK_PACK_PATH, git("cat-file", "blob", by_path[APP + references.COOKBOOK_PACK_PATH][0]), references.COOKBOOK_PACK_ROW)
    references.verify_bytes(references.PRACTICAL_PACK_PATH, git("cat-file", "blob", by_path[APP + references.PRACTICAL_PACK_PATH][0]), references.PRACTICAL_PACK_ROW)
    references.verify_bytes(references.HISTORY_CIVICS_PATH, git("cat-file", "blob", by_path[APP + references.HISTORY_CIVICS_PATH][0]), references.HISTORY_CIVICS_ROW)
    preflight_raw = git("cat-file", "blob", by_path[APP + references.PREFLIGHT_PATH][0])
    if references.italian_code_pin(preflight_raw)!=references.ITALIAN_ROW:
        raise ValueError("Export Italian Academy code pin differs.")
    references.verify_bytes(references.ITALIAN_PATH,
                            git("cat-file","blob",by_path[APP+references.ITALIAN_PATH][0]),references.ITALIAN_ROW)
    if references.classics_code_pin(preflight_raw) != references.CLASSICS_ROW:
        raise ValueError("Export Academy classics code pin differs.")
    references.verify_bytes(references.CLASSICS_PATH,
                            git("cat-file", "blob", by_path[APP + references.CLASSICS_PATH][0]),
                            references.CLASSICS_ROW)
    if references.cookbook_code_pin(preflight_raw) != references.COOKBOOK_PACK_ROW or references.practical_code_pin(preflight_raw) != references.PRACTICAL_PACK_ROW:
        raise ValueError("Export practical/cookbook code pins differ.")
    foundation_row=references.parse_foundations_manifest(git("cat-file", "blob", by_path[APP + references.FOUNDATIONS_MANIFEST][0]))
    if foundation_row != references.FOUNDATIONS_ROW or foundation_row != references.foundation_code_pin(git("cat-file", "blob", by_path[APP + references.PREFLIGHT_PATH][0])):
        raise ValueError("Export foundational Academy code and manifest differ.")
    references.verify_bytes(references.FOUNDATIONS_PATH, git("cat-file", "blob", by_path[APP + references.FOUNDATIONS_PATH][0]), foundation_row)
    geography_pin=references.geography_code_pin(git("cat-file","blob",by_path[APP+references.PREFLIGHT_PATH][0]))
    if geography_pin!=references.GEOGRAPHY_ROW:
        raise ValueError("Export Academy geography code pin differs.")
    references.verify_bytes(references.GEOGRAPHY_PATH,git("cat-file","blob",by_path[APP+references.GEOGRAPHY_PATH][0]),geography_pin)
    records = []
    temporary = output.with_name(output.name + ".partial")
    if temporary.exists():
        raise FileExistsError(temporary)
    try:
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path, sha, size in files:
                content = git("cat-file", "blob", sha)
                if len(content) != size:
                    raise ValueError("Git object changed: " + path)
                add(archive, path, content)
                records.append({"path": path, "bytes": size, "sha256": hashlib.sha256(content).hexdigest()})
            for archive_name in packs.ORIGINAL_ARCHIVES:
                book_path=APP+"packs/"+archive_name
                if book_path in by_path:
                    raise ValueError("Full-book archives are generated from the single original, never tracked duplicates.")
                book_data=original_book_archive(commit, archive_name)
                add(archive,book_path,book_data)
                records.append({"path":book_path,"bytes":len(book_data),"sha256":hashlib.sha256(book_data).hexdigest()})
            instructions = f"""MOCHI 2.0 — clean runtime export
Source commit: {source_sha or commit}
Verified content-tree identifier: {tree}

Extract this entire ZIP to a normal local folder. There are only two Windows
entry points: MOCHI 2.0/MOCHI.bat launches the native chat and UPDATE.bat
applies signed updates. The launcher opens the canonical HTML interface;
do not launch the HTML, bootstrap.py or run.py separately.
UPDATE.bat --verify-references rechecks the bundled reference assets offline.

If this is the complete personal Windows x64 offline kit (offline-kit/ is
present), read OFFLINE-KIT-README.txt. If necessary, manually install the
supplied publisher-signed Python 3.13 x64 and VC runtime prerequisites.
Double-click MOCHI.bat with no arguments. It verifies and installs the pinned
offline payload into an isolated environment, starts the local background
server, and opens the chat. Setup stays visible until the server is ready;
then the command window closes. No Ollama, API key or internet is required
for the native profile. Windows creates three color-coordinated desktop
shortcuts after successful setup: MOCHI (quiet native chat), MOCHI Run
(visible offline diagnostics, or local Ollama if that profile was prepared)
and MOCHI Updater (the existing signed-update tool). Existing links are
never replaced. They refer to this installation, so keep its folder in place.
Use the interface Quit control or MOCHI.bat --stop-background before updating.
Keep the verified kit available and preserve your private data.

If this is only the source ZIP (no offline-kit/), double-click MOCHI.bat
from the extracted folder. On a new Windows installation, the launcher may
ask to install the official Python prerequisite, then offers one-time setup
profiles: 1 recommended (English voice), 2 English + Italian voices,
3 English voice + local Ollama, 4 both voices + local Ollama, 5 prepared
offline installation with no downloads, or 0 cancel. Internet and disk
space are required for options 1–4; all downloads require your choice.
The bundled books are verified locally; no account or cloud key is needed.
Setup checks the selected components before opening the local chat and
creating desktop shortcuts. Subsequent ordinary launches use the recorded
profile and open native offline chat without downloading updates or models.
Choose MOCHI Run for the prepared local model or visible diagnostics.
For an existing installation, use the existing signed updater. If upgrading
a pre-shortcut release, rerun the same signed update once to restore all
three icon files, then launch MOCHI. Never replace your private data.
The source-only ZIP does not bundle Python, dependency wheels, speech weights,
or Ollama; see RELEASING.md for preparing a completely offline kit.

This is a runtime source archive, not a signed update, not a compiled EXE.
It contains native v1, local language and artwork assets, and the exact
original learning-book archives. No saved memory, credentials, private runtime
files, dev tests, v2 experimental weights or extension/dev entrypoints are
included. Back up an existing installation before migrating. The original
synthesizer is an explicit alternative, not a silent fallback.

No signed release or clean Windows installation is implied by this ZIP.
"""
            instruction_data = instructions.encode("utf-8")
            add(archive, "START-HERE.txt", instruction_data)
            records.append({"path":"START-HERE.txt", "bytes":len(instruction_data),
                            "sha256": hashlib.sha256(instruction_data).hexdigest()})
            manifest = {"format":"mochi-runtime-source-export/1", "source_commit":source_sha or commit,
                        "git_tree":tree, "signed_update":False, "contains_owner_data":False,
                        "requires_prepared_dependencies":True, "optional_piper_assets_bundled":False,
                        "training_source_integrity":training,
                        "files":records}
            add(archive, "EXPORT-MANIFEST.json", (json.dumps(manifest,indent=2)+"\n").encode())
        with zipfile.ZipFile(temporary) as check:
            if check.testzip() is not None:
                raise ValueError("Export ZIP failed integrity validation.")
            for row in records:
                if hashlib.sha256(check.read("MOCHI-export/" + row["path"])).hexdigest() != row["sha256"]:
                    raise ValueError("Export manifest mismatch: " + row["path"])
        temporary.replace(output)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {"archive": str(output), "files": len(records), "bytes":output.stat().st_size,
            "sha256":hashlib.sha256(output.read_bytes()).hexdigest(), "source_commit":source_sha or commit, "tree":tree}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--source-sha", help="Exact published commit SHA, if the verified local tree is a mirror.")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.ref,args.output,args.source_sha), indent=2))


if __name__ == "__main__":
    main()
