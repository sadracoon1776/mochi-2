"""Verify, stage, back up, and install signed MOCHI releases from GitHub."""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import stat
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from mochi_model import reference_preflight as references
from mochi_model import packs as full_books

HERE = Path(__file__).resolve().parent
SOURCE = "https://github.com/sadracoon1776/mochi-2/releases/latest/download/mochi-update.zip"
SIGNATURE_SOURCE = SOURCE + ".sig"
PUBLIC_KEY_NAME = ".mochi-update-public-key.pem"
SIGNATURE_BYTES = 64
SIGNATURE_CONTEXT = b"MOCHI 2.0 signed update archive v1\0"
FOLDER = "MOCHI 2.0"
INTERFACE = "Mochi-2 Interface.html"
# A signed release may refresh only the fixed opening reference inventory.
# Everything in data/ and arbitrary owner-created packs remain protected.
LANGUAGE_ASSETS = frozenset(name for name in references.PATHS
                            if name.startswith(("mochi_model/lexicon/", "mochi_model/pronunciation/")))
SHORTCUT_ICONS = frozenset({"icons/mochi.ico", "icons/run.ico", "icons/updater.ico"})
VOICE_REFERENCES = frozenset({"MOCHI Voice Sample 1.mp4", "MOCHI Voice Sample 2.mp4"})
OPENVOICE_RUNTIME = frozenset({"OpenVoice-main/LICENSE", *(
    f"OpenVoice-main/openvoice/{name}" for name in
    ("__init__.py", "models.py", "commons.py", "attentions.py", "modules.py", "transforms.py")
)})
# Exact immutable cuneiform assets; do not authorize arbitrary binary,
# compressed or documentation files under mochi_model.
CUNEIFORM_ASSETS = {
    "mochi_model/palette.json.zlib": (48630,"84d18a5ffc145cdb7c99060ae8f19379080debf3e942db1f07ad5a026282a902"),
    "mochi_model/NotoSansCuneiform-Regular.otf": (433748,"ac997e70013545b311a1703eacd3d8dea080b7b9e17924a69391a6f568b9c023"),
    "mochi_model/NotoSansCuneiform-OFL.txt": (4385,"83e16aed35737ea80911a82938ad4bfe762fde24928010c2c80d21ece07bec14"),
    "mochi_model/cuneiform-font-source.json": (1091,"4c0d05c54df46db89687b880ecb7a3a14d346e45be7dc7b51fd297915e77ef04"),
    "mochi_model/cuneiform-source.md": (1499,"716a2e806b1c5f0cc573ba0c8f3d0696931284c15a37cefdabe43650f2f93692"),
}
CUNEIFORM_LOOKUP = "mochi_model/cuneiform_lookup.py"
CUNEIFORM_PATHS = frozenset(CUNEIFORM_ASSETS) | {CUNEIFORM_LOOKUP}
CUNEIFORM_FOLDED_PATHS = frozenset(name.casefold() for name in CUNEIFORM_PATHS)
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_UNPACKED = 768 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20_000
MAX_COMPRESSION_RATIO = 1_000


def signing_message(data: bytes) -> bytes:
    """Authenticate a domain-separated digest of the complete, unmodified ZIP."""
    if not data or len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("The update archive is empty or exceeds the allowed size.")
    return SIGNATURE_CONTEXT + hashlib.sha256(data).digest()


def _trusted_public_key():
    """Load only a locally provisioned trust anchor, never one from a release."""
    path = HERE / PUBLIC_KEY_NAME
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"No trusted update key configured ({PUBLIC_KEY_NAME}).")
    if path.stat().st_size > 4096:
        raise ValueError("The trusted update key exceeds the allowed size.")
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.exceptions import UnsupportedAlgorithm
    except ImportError as error:
        raise ValueError("Signature verification requires cryptography; install the local dependencies first.") from error
    try:
        key = load_pem_public_key(path.read_bytes())
    except (ValueError, TypeError, UnsupportedAlgorithm) as error:
        raise ValueError("The trusted update key is invalid.") from error
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("The trusted update key must be Ed25519.")
    return key


def verify_update(data: bytes, signature: bytes, public_key) -> None:
    from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("The release signature is missing or malformed.")
    try:
        public_key.verify(signature, signing_message(data))
    except (InvalidSignature, UnsupportedAlgorithm) as error:
        raise ValueError("The release signature could not be verified with the trusted key.") from error


def _download(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "MOCHI-Updater/2.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("A release asset is empty or exceeds its size limit.")
    return data


def _local_asset(path: Path, limit: int) -> bytes:
    """Read an explicitly selected local release without fetching anything."""
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("A local release asset is empty or exceeds its size limit.")
    return data


def _portable_parts(name: str) -> bool:
    # The same release must address the same files on Windows and POSIX.
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}
    return all(part and part not in {".", ".."} and not part.endswith((".", " "))
               and not any(ord(c) < 32 or c in '<>:"|?*\\' for c in part)
               and part.split(".")[0].upper() not in reserved
               for part in name.split("/"))


def wanted(name: str) -> bool:
    """Allow program files only; never replace runtime data, models, or user notes."""
    path = PurePosixPath(name)
    if (not name or not _portable_parts(name) or name.endswith("/") or ".." in path.parts or path.is_absolute()
            or ":" in name or "\\" in name or not path.parts):
        return False
    # Only the six reviewed vendor modules and their license. Never install
    # arbitrary vendor demos, executable dependencies, checkpoints or media.
    if (name in OPENVOICE_RUNTIME or name in VOICE_REFERENCES or name in SHORTCUT_ICONS
            or name in CUNEIFORM_ASSETS or name in references.PATHS or name == references.MANIFEST):
        return True
    if path.parts[0] == "packs":
        return len(path.parts) == 2 and path.suffix == ".zip"
    if path.parts[0] in ("mochi", "mochi_model"):
        if any(part.lower() in {"build", "data", "__pycache__"} for part in path.parts):
            return False
        keep_yours = path.suffix == ".txt" and (HERE / name).exists()
        return path.suffix.lower() in {".py", ".json", ".html", ".js", ".txt"} and not keep_yours
    if len(path.parts) == 1:
        if name in (INTERFACE, "requirements.txt"):
            return True
        if path.suffix.lower() in {".py", ".bat"} and name in {
            "run.py", "update.py", "bootstrap.py", "MOCHI.bat", "UPDATE.bat"
        }:
            return True
    return False


def _target(name: str) -> Path:
    """Resolve an allowed path without following any local symlink outside the install."""
    if not wanted(name):
        raise ValueError(f"Refusing to access an unapproved path: {name}")
    # Repository ZIP installs keep the primary UI one level above the app.
    # Only this exact, already-present file may be updated outside HERE.
    if name == INTERFACE and HERE.name == FOLDER:
        primary = HERE.parent / INTERFACE
        if primary.is_symlink():
            raise ValueError(f"Refusing to replace a symbolic link: {primary}")
        if primary.is_file():
            return primary
    root = HERE.resolve()
    parts = PurePosixPath(name).parts
    target = HERE.joinpath(*parts)
    if target.is_symlink():
        raise ValueError(f"Refusing to replace a symbolic link: {name}")
    parent = HERE
    for part in parts[:-1]:
        parent = parent / part
        if parent.is_symlink():
            raise ValueError(f"Refusing to follow a symbolic-link directory: {parent}")
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"An update parent path is not a directory: {parent}")
    resolved_parent = target.parent.resolve()
    if resolved_parent != root and root not in resolved_parent.parents:
        raise ValueError(f"Update path escapes the installation folder: {name}")
    return target


def newer_files(data: bytes) -> dict[str, bytes]:
    """Validate the archive and return only approved, changed program files."""
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("The update archive is larger than the allowed limit.")
    changed: dict[str, bytes] = {}
    seen: set[str] = set()
    incoming_references = {}
    incoming_originals = set()
    incoming_manifest = None
    incoming_foundations = {}
    incoming_preflight = None
    incoming_cookbook = None
    cookbook_legacy = False
    incoming_practical = None
    incoming_history_civics = None
    incoming_geography = None
    incoming_classics = None
    incoming_cuneiform = set()
    incoming_cuneiform_lookup = False
    incoming_italian = None
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("The update archive contains too many entries.")
        total = sum(item.file_size for item in entries)
        if total > MAX_TOTAL_UNPACKED:
            raise ValueError("The update archive expands beyond the allowed size.")
        for entry in entries:
            unix_mode = entry.external_attr >> 16
            if stat.S_ISLNK(unix_mode):
                raise ValueError(f"The update archive contains a symbolic link: {entry.filename}")
            if entry.flag_bits & 0x1:
                raise ValueError("Encrypted update archive entries are not supported.")
            if entry.file_size and (
                entry.compress_size == 0
                or entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO
            ):
                raise ValueError(f"The update archive contains an unsafe compression ratio: {entry.filename}")
        # Only decompress after checking metadata and expansion limits for every entry.
        if archive.testzip() is not None:
            raise ValueError("The update archive failed its CRC integrity check.")
        opening_manifest = any(e.filename.split("/", 2)[1:] == [FOLDER, references.MANIFEST]
                               for e in entries)
        local_reference_rows = {}
        if opening_manifest:
            try:
                local_reference_rows = references.parse(references.local_bytes(HERE, references.MANIFEST, 32_000))
            except (OSError, ValueError):
                pass  # an older checkout may not yet have the opening manifest
        for entry in entries:
            if entry.is_dir():
                continue
            parts = entry.filename.split("/", 2)
            if (len(parts)==3 and parts[1]==FOLDER
                    and parts[2].casefold() in CUNEIFORM_FOLDED_PATHS
                    and parts[2] not in CUNEIFORM_PATHS):
                raise ValueError("Refusing a noncanonical case variant of a pinned cuneiform path.")
            if (len(parts) == 3 and parts[1] == FOLDER
                    and parts[2].casefold() in {p.casefold() for p in (references.COOKBOOK_PACK_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH)}
                    and parts[2] not in {references.COOKBOOK_PACK_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH}):
                raise ValueError("Refusing a noncanonical case variant of a pinned companion path.")
            if len(parts) == 2 and parts[1] == INTERFACE:
                name = INTERFACE
            elif len(parts) == 2 and parts[1] in VOICE_REFERENCES:
                name = parts[1]
            elif len(parts) == 3 and parts[1] == "OpenVoice-main" and "OpenVoice-main/" + parts[2] in OPENVOICE_RUNTIME:
                name = "OpenVoice-main/" + parts[2]
            elif len(parts) == 3 and parts[1] == FOLDER and wanted(parts[2]):
                name = parts[2]
                # Knowledge packs may be user-installed or customized; only add missing packs.
                if name.startswith("packs/") and name.removeprefix("packs/") not in full_books.ORIGINAL_ARCHIVES and name not in {references.DATA_PACK_PATH, references.COOKBOOK_PACK_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH} and (HERE / name).exists() and (
                        not opening_manifest or name not in references.PATHS | {references.DATA_PACK_PATH}):
                    continue
            else:
                continue
            # Defaults are only added when missing, including an existing
            # repository-root sample. Never overwrite an owner's audio.
            if name in VOICE_REFERENCES:
                root_sample = HERE.parent / name if HERE.name == FOLDER else HERE / name
                if (HERE / name).exists() or (HERE / name).is_symlink() or root_sample.exists() or root_sample.is_symlink():
                    continue
            key = name.casefold()
            companion_paths = references.FOUNDATIONS_FILES | {references.PREFLIGHT_PATH, references.TAXONOMY_PATH, references.DATA_PACK_PATH, references.COOKBOOK_PACK_PATH, references.GEOGRAPHY_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH}
            if key in {p.casefold() for p in companion_paths} and name not in companion_paths:
                raise ValueError("Refusing a noncanonical case variant of a pinned companion path.")
            if key in seen:
                raise ValueError(f"The update archive contains a duplicate path: {name}")
            seen.add(key)
            new = archive.read(entry)
            target = _target(name)
            old = target.read_bytes() if target.is_file() else None
            if name.startswith("packs/") and (original_archive := name.removeprefix("packs/")) in full_books.ORIGINAL_ARCHIVES:
                full_books.verify_original_archive(new, original_archive)
                incoming_originals.add(original_archive)
                records = full_books.ORIGINAL_ARCHIVES[original_archive]
                # A source checkout already has canonical originals. Don't
                # add a redundant archive or overwrite owner-modified assets.
                originals = [HERE.parent / full_books.original_source_path(ident) for ident in records]
                if any(p.exists() or p.is_symlink() for p in originals):
                    if not all(p.is_file() and not p.is_symlink() for p in originals):
                        raise ValueError("Partial original book shelf; restore original sources before updating.")
                    for ident in records:
                        full_books._full_book_bytes(ident,HERE)
                    continue
                if old is not None:
                    full_books.verify_original_archive(old, original_archive)
                    continue  # already available; no rewrite
            if name in references.FOUNDATIONS_FILES:
                incoming_foundations[name] = new
            if name == references.PREFLIGHT_PATH:
                incoming_preflight = new
            if name == references.GEOGRAPHY_PATH:
                incoming_geography = new
            if name == references.TAXONOMY_PATH:
                references.verify_bytes(name, new, references.TAXONOMY_ROW)
            if name == references.DATA_PACK_PATH:
                references.verify_bytes(name, new, references.DATA_PACK_ROW)
                if old is not None and old != new:
                    raise ValueError("Existing Data study archive differs from the shipped version; back it up before restoring.")
            if name == references.COOKBOOK_PACK_PATH:
                incoming_cookbook = new
                if old is not None and old != new:
                    old_row = (len(old), hashlib.sha256(old).hexdigest())
                    if old_row == references.COOKBOOK_PREVIOUS_ROW:
                        cookbook_legacy = True
                    elif old_row != references.COOKBOOK_PACK_ROW:
                        raise ValueError("Existing cookbook archive differs from the shipped version; back it up before restoring.")
            if name == references.PRACTICAL_PACK_PATH:
                incoming_practical = new
                if old is not None and old != new:
                    if (len(old), hashlib.sha256(old).hexdigest()) != references.PRACTICAL_PACK_ROW:
                        raise ValueError("Existing practical archive differs from the shipped version; back it up before restoring.")
            if name == references.HISTORY_CIVICS_PATH:
                incoming_history_civics = new
                if old is not None and old != new:
                    if (len(old), hashlib.sha256(old).hexdigest()) != references.HISTORY_CIVICS_ROW:
                        raise ValueError("Existing history and civics archive differs from the shipped version; back it up before restoring.")
            if name==CUNEIFORM_LOOKUP:
                incoming_cuneiform_lookup=True
            if name in CUNEIFORM_ASSETS:
                incoming_cuneiform.add(name)
                references.verify_bytes(name,new,CUNEIFORM_ASSETS[name])
                if old is not None and old!=new:
                    # Preserve modified local copies instead of silently
                    # replacing them. Git CRLF is permitted for text only.
                    canonical=old.replace(b"\r\n",b"\n") if name.endswith((".txt",".json",".md")) else old
                    if canonical!=new:
                        raise ValueError("Existing cuneiform asset differs from the shipped original; back up before restoring.")
            if name == references.CLASSICS_PATH:
                incoming_classics=new
                references.verify_bytes(name,new,references.CLASSICS_ROW)
                if old is not None and old!=new:
                    raise ValueError("Existing Academy classics archive differs from the shipped version; back up before restoration.")
            if name == references.ITALIAN_PATH:
                incoming_italian=new
                references.verify_bytes(name,new,references.ITALIAN_ROW)
                if old is not None and old!=new:
                    raise ValueError("Existing Italian Academy archive differs; back up before restoration.")
            if name == references.MANIFEST:
                incoming_manifest = references.parse(new)
            if opening_manifest and name in references.PATHS:
                incoming_references[name] = new
                # Only a previously pinned shipped ZIP may be replaced. Do
                # not clobber a custom or unreadable local archive.
                if name.startswith("packs/") and old is not None and old != new:
                    pinned = local_reference_rows.get(name)
                    if pinned is None or (len(old), hashlib.sha256(old).hexdigest()) != pinned:
                        raise ValueError(f"Existing reference archive differs from the shipped version: {name}. "
                                         "Back up your local archive before restoring the verified release.")
            if name in references.PATHS or name in {references.TAXONOMY_PATH,references.GEOGRAPHY_PATH} or name in references.FOUNDATIONS_FILES:
                same = old == new
            elif old is not None and target.suffix.lower() in {".py", ".json", ".html", ".js", ".txt", ".bat"}:
                same = old.replace(b"\r\n", b"\n") == new.replace(b"\r\n", b"\n")
            else:
                same = old == new
            if not same:
                changed[name] = new
    if (incoming_cuneiform or incoming_cuneiform_lookup) and incoming_cuneiform!=set(CUNEIFORM_ASSETS):
        raise ValueError("Signed release is missing pinned cuneiform assets.")
    if opening_manifest:
        if incoming_manifest is None or set(incoming_references) != references.PATHS:
            raise ValueError("Signed release is missing opening reference assets.")
        for name, row in incoming_manifest.items():
            references.verify_bytes(name, incoming_references[name], row)
        if references.TAXONOMY_PATH.casefold() not in seen:
            raise ValueError("Signed release is missing the pinned noun taxonomy.")
        if references.DATA_PACK_PATH.casefold() not in seen:
            raise ValueError("Signed release is missing the pinned Star Trek Data companion.")
        if incoming_originals != set(full_books.ORIGINAL_ARCHIVES):
            raise ValueError("Signed release is missing a complete original reference archive.")
    if opening_manifest and incoming_classics is None:
        raise ValueError("Signed release is missing the pinned Academy classics companion.")
    italian_pin=(references.italian_code_pin(incoming_preflight) if incoming_preflight is not None else references.ITALIAN_ROW)
    if incoming_italian is not None:
        if italian_pin!=references.ITALIAN_ROW:
            raise ValueError("Incoming Italian Academy source has no matching code pin.")
    elif italian_pin is not None and (opening_manifest or italian_pin!=references.ITALIAN_ROW):
        raise ValueError("Signed release is missing pinned Italian Academy sources.")
    pin = (references.foundation_code_pin(incoming_preflight) if incoming_preflight is not None
           else references.FOUNDATIONS_ROW)
    if opening_manifest or incoming_foundations or pin != references.FOUNDATIONS_ROW:
        if set(incoming_foundations) != references.FOUNDATIONS_FILES:
            raise ValueError("Signed release is missing the complete foundational Academy companion.")
        row = references.parse_foundations_manifest(incoming_foundations[references.FOUNDATIONS_MANIFEST])
        if row != pin:
            raise ValueError("Incoming foundational Academy manifest and signed code pin differ.")
        references.verify_bytes(references.FOUNDATIONS_PATH, incoming_foundations[references.FOUNDATIONS_PATH], row)
    # Full release inventories must contain the companion. A partial updater
    # may leave an unchanged pin alone but cannot remove/change it silently.
    cookbook_pin = (references.cookbook_code_pin(incoming_preflight) if incoming_preflight is not None
                    else references.COOKBOOK_PACK_ROW)
    if cookbook_pin == references.COOKBOOK_PREVIOUS_ROW or (cookbook_legacy and cookbook_pin != references.COOKBOOK_PACK_ROW):
        raise ValueError("Only the verified original cookbook 1.1 to 1.2 migration is supported; refusing downgrade or other replacement.")
    if opening_manifest or incoming_cookbook is not None or cookbook_pin != references.COOKBOOK_PACK_ROW:
        if incoming_cookbook is None:
            raise ValueError("Signed release is missing the pinned World Home Cooking companion.")
        references.verify_bytes(references.COOKBOOK_PACK_PATH, incoming_cookbook, cookbook_pin)
    practical_pin = (references.practical_code_pin(incoming_preflight) if incoming_preflight is not None
                     else references.PRACTICAL_PACK_ROW)
    if opening_manifest or incoming_practical is not None or practical_pin != references.PRACTICAL_PACK_ROW:
        if incoming_practical is None:
            raise ValueError("Signed release is missing the pinned Practical Home and Trail companion.")
        references.verify_bytes(references.PRACTICAL_PACK_PATH, incoming_practical, practical_pin)
    history_pin = (references.history_civics_code_pin(incoming_preflight) if incoming_preflight is not None
                   else references.HISTORY_CIVICS_ROW)
    if opening_manifest or incoming_history_civics is not None or history_pin != references.HISTORY_CIVICS_ROW:
        if incoming_history_civics is None:
            raise ValueError("Signed release is missing the pinned history and civics companion.")
        references.verify_bytes(references.HISTORY_CIVICS_PATH, incoming_history_civics, history_pin)
    geo_pin=(references.geography_code_pin(incoming_preflight) if incoming_preflight is not None else references.GEOGRAPHY_ROW)
    if incoming_geography is not None:
        if geo_pin is None:raise ValueError("Signed release geography has no code pin.")
        references.verify_bytes(references.GEOGRAPHY_PATH,incoming_geography,geo_pin)
    elif geo_pin is not None and (opening_manifest or geo_pin!=references.GEOGRAPHY_ROW):
        raise ValueError("Signed release is missing pinned Academy geography.")
    return changed


def _atomic_write(target: Path, data: bytes) -> None:
    from mochi.core import atomic_binary_write
    atomic_binary_write(target, lambda stream: stream.write(data))


def install_files(changed: dict[str, bytes]) -> Path | None:
    """Install as one recoverable transaction; restore every touched file on failure."""
    if not changed:
        return None
    backup_root = HERE / "backups"
    if backup_root.is_symlink():
        raise ValueError("Refusing to write backups through a symbolic link.")
    backup = backup_root / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    # Validate every destination before touching the first file. A directory
    # named like a program file is not a new file and cannot be rolled back by unlink.
    targets = {}
    seen = set()
    for name in changed:
        target = _target(name)
        key = str(target.resolve()).casefold()
        if key in seen or (target.exists() and not target.is_file()):
            raise ValueError(f"Refusing a duplicate or non-regular update destination: {name}")
        seen.add(key)
        targets[name] = target
    from mochi_model.runtime_guard import INCOMPLETE_UPDATE_NAME
    marker = HERE / INCOMPLETE_UPDATE_NAME
    if marker.exists() or marker.is_symlink():
        raise ValueError("A previous update is incomplete. Review its backup and marker before retrying.")
    # Persist intent before changing any program file. On process termination
    # the marker survives and the new launcher refuses a potentially mixed build.
    _atomic_write(marker, ("Backup: " + str(backup) + "\nFiles:\n" +
                           "\n".join(targets) + "\n").encode("utf-8"))
    originals: dict[Path, bytes | None] = {}
    try:
        for name, new in changed.items():
            target = targets[name]
            old = target.read_bytes() if target.is_file() else None
            if old is not None:
                _atomic_write(backup / name, old)
            originals[target] = old
            _atomic_write(target, new)
    except Exception as install_error:
        failed = []
        # A second disk/access failure during recovery must not prevent
        # restoration of the remaining files in this transaction.
        for target, old in reversed(list(originals.items())):
            try:
                if old is None:
                    target.unlink(missing_ok=True)
                else:
                    _atomic_write(target, old)
            except OSError:
                failed.append(str(target))
        if failed:
            raise OSError("Rollback incomplete; do not launch. Restore failed files from "
                          f"{backup}: " + ", ".join(failed)) from install_error
        marker.unlink()
        raise
    marker.unlink()
    return backup if any(value is not None for value in originals.values()) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="Install without an interactive confirmation.")
    parser.add_argument("--archive", type=Path, help="Install a local signed ZIP; no network access.")
    parser.add_argument("--signature", type=Path, help="Detached signature for --archive (default: ZIP filename plus .sig).")
    parser.add_argument("--verify-references", action="store_true",
                        help="Verify the local opening reference package without downloading or installing.")
    args = parser.parse_args(argv)
    if args.verify_references:
        if args.archive or args.signature or args.yes:
            parser.error("--verify-references cannot be combined with update options")
        try:
            references.report(HERE)
            print(f"Opening Academy classics verified: {references.verify_classics(HERE):,} bytes.")
            print(f"Opening Italian Academy sources verified: {references.verify_italian(HERE):,} bytes.")
            size = references.verify_foundations(HERE)
            print(f"Opening foundational Academy cards verified: {size:,} bytes.")
            size=references.verify_geography(HERE)
            print(f"Opening Academy geography verified: {size:,} bytes.")
            size = references.verify_taxonomy(HERE)
            print(f"Opening local noun taxonomy verified: {size:,} bytes.")
            size = references.verify_data_pack(HERE)
            print(f"Opening Star Trek Data study pack verified: {size:,} bytes.")
            size = references.verify_cookbook_pack(HERE)
            print(f"Opening World Home Cooking study pack verified: {size:,} bytes.")
            size = references.verify_practical_pack(HERE)
            print(f"Opening Practical Home and Trail study pack verified: {size:,} bytes.")
            size = references.verify_history_civics(HERE)
            print(f"Opening history and civics study pack verified: {size:,} bytes.")
            full_books.report_full_books(HERE)
            full_books.report_academy_originals(HERE)
            return 0
        except (OSError, ValueError) as error:
            print(f"Opening reference package check failed: {error}")
            return 2
    if args.signature and not args.archive:
        parser.error("--signature requires --archive")

    from mochi_model.runtime_guard import installation_lease, RuntimeBusyError, INCOMPLETE_UPDATE_NAME
    try:
        with installation_lease(HERE):
            marker = HERE / INCOMPLETE_UPDATE_NAME
            if marker.exists() or marker.is_symlink():
                print("A previous MOCHI update is incomplete; review its backup and marker before retrying.")
                return 2
            return _run_update(args)
    except RuntimeBusyError as error:
        print(error)
        return 2
    except OSError as error:
        print(f"Cannot acquire the MOCHI installation lease: {error}")
        return 2


def _run_update(args) -> int:
    print("Checking local signed MOCHI release..." if args.archive else "Checking GitHub for signed MOCHI releases...")
    try:
        public_key = _trusted_public_key()
        signature = (_local_asset(args.signature or Path(str(args.archive) + ".sig"), SIGNATURE_BYTES)
                     if args.archive else _download(SIGNATURE_SOURCE, SIGNATURE_BYTES))
        if len(signature) != SIGNATURE_BYTES:
            raise ValueError("The release signature is missing or malformed.")
        data = _local_asset(args.archive, MAX_ARCHIVE_BYTES) if args.archive else _download(SOURCE, MAX_ARCHIVE_BYTES)
        verify_update(data, signature, public_key)
        print("Release signature verified.")
        changed = newer_files(data)
    except (OSError, urllib.error.URLError, zipfile.BadZipFile) as error:
        print(f"Update check unavailable; installed version unchanged: {error}")
        return 2 if args.archive else 0
    except ValueError as error:
        print(f"Update rejected; no local files were changed: {error}")
        return 2 if args.archive else 0

    if not changed:
        print("MOCHI is already up to date.")
        return 0
    print("Updates are available:")
    print("\n".join("  " + name for name in sorted(changed)))
    if not args.yes:
        try:
            answer = input("Install these updates? (y/n) ").strip().lower()
        except EOFError:
            answer = "n"
        if answer != "y":
            print("Update skipped; installed files were not changed.")
            return 0
    try:
        backup = install_files(changed)
    except (OSError, ValueError) as error:
        print(f"Update failed and rollback was attempted: {error}")
        return 1
    print("Update installed.")
    if backup:
        print(f"Previous files backed up to: {backup}")
    print("Dependencies will be checked by the launcher before MOCHI starts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
