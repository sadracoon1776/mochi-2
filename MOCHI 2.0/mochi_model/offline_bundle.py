"""Verified, local-only installation preparation for the Windows x64 kit.

The trusted runtime carries the exact package manifest. An untrusted copy in a
download cannot add a dependency, change its hash, or direct a file write.
Personal assets remain outside signed app updates and existing data is retained.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

MANIFEST = Path(__file__).with_name("offline_install_manifest.json")
MAX_FILE = 300 * 1024 * 1024
MAX_TOTAL = 490 * 1024 * 1024
MAX_ENTRIES = 120
LOCK = "requirements.lock"
ALLOWED_ASSET_PREFIXES = ("assets/reference/", "assets/voice/openvoice/",
                          "assets/voice/vosk-model-small-en-us-0.15/")


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _contained(root, name):
    p = PurePosixPath(name)
    if (p.is_absolute() or not p.parts or any(not re.fullmatch(r"[A-Za-z0-9_.+\-]+", part)
                                               or part in {".", ".."} for part in p.parts)
            or p.as_posix() != name):
        raise ValueError("Unsafe offline kit path")
    target = root.joinpath(*p.parts)
    for parent in (target, *target.parents):
        if parent == root:
            break
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            raise ValueError("Symbolic links/junctions are not accepted in the kit")
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Offline kit path escapes its root")
    return target


def _manifest(path=MANIFEST):
    if path.stat().st_size > 64000:
        raise ValueError("Offline manifest too large")
    value = json.loads(path.read_text(encoding="utf-8"))
    if (value.get("format") != "mochi-offline-win-amd64-cp313/1"
            or not isinstance(value.get("files"), list)
            or not 1 <= len(value["files"]) <= MAX_ENTRIES):
        raise ValueError("Unrecognized offline kit manifest")
    seen, total = set(), 0
    for row in value["files"]:
        if not isinstance(row, dict) or set(row) != {"file", "bytes", "sha256"}:
            raise ValueError("Invalid offline kit entry")
        name = row["file"]
        if (not isinstance(name, str) or name in seen or type(row["bytes"]) is not int
                or not 0 < row["bytes"] <= MAX_FILE
                or not isinstance(row["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", row["sha256"])):
            raise ValueError("Invalid or duplicate offline kit entry")
        if not (name == LOCK or (name.startswith("wheels/") and name.endswith(".whl")
                                 and name.count("/") == 1)
                or name.startswith(ALLOWED_ASSET_PREFIXES)
                or name in ("prerequisites/python-3.13.16-amd64.exe",
                            "prerequisites/vc_redist.x64.exe")):
            raise ValueError("Unsupported offline kit entry")
        seen.add(name)
        total += row["bytes"]
    if LOCK not in seen or total > MAX_TOTAL:
        raise ValueError("Incomplete or oversized offline kit")
    return value["files"]


def verify(root, manifest=MANIFEST):
    root = Path(root).resolve(strict=True)
    rows = _manifest(manifest)
    for row in rows:
        path = _contained(root, row["file"])
        if (not path.is_file() or path.stat().st_size != row["bytes"]
                or _digest(path) != row["sha256"]):
            raise ValueError(f"Missing or modified offline kit file: {row['file']}")
    return rows


def compatible():
    return (sys.platform == "win32" and sys.version_info[:2] == (3, 13)
            and platform.machine().lower() in {"amd64", "x86_64"}
            and sys.maxsize > 2**32)


def destinations(root, data, rows):
    root, data = Path(root).resolve(), Path(data)
    if data.is_symlink() or getattr(data,"is_junction",lambda: False)():
        raise ValueError("Refusing redirected personal data directory")
    data = data.resolve()
    result = []
    for row in rows:
        if not row["file"].startswith("assets/"):
            continue
        source = _contained(root, row["file"])
        target = _contained(data, row["file"].removeprefix("assets/"))
        if target.exists():
            if not target.is_file() or target.stat().st_size != row["bytes"] or _digest(target) != row["sha256"]:
                raise ValueError(f"Existing personal asset differs; not replacing {target.relative_to(data)}")
            # If an interrupted exclusive publication left its reserved
            # stage, revisit this already verified asset only for cleanup.
            stage = target.parent / ".mochi-atomic.stage"
            if not (stage.exists() or stage.is_symlink()):
                continue
        result.append((source, target, row))
    return result


def install_assets(pending):
    from mochi.core import atomic_binary_write
    for source, target, row in pending:
        def before():
            if target.exists() or target.is_symlink():
                if (target.is_symlink() or not target.is_file()
                        or target.stat().st_size != row["bytes"] or _digest(target) != row["sha256"]):
                    raise ValueError("Existing personal asset differs; not replacing it.")
                return True
            return None
        def render(out):
            length=0; digest=hashlib.sha256()
            with source.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    length += len(block)
                    if length > row["bytes"]:
                        raise ValueError("Offline asset changed during copying")
                    out.write(block)
                    digest.update(block)
            if length != row["bytes"] or digest.hexdigest() != row["sha256"]:
                raise ValueError("Offline asset changed during copying")
        # Preserve exclusive no-overwrite publication.
        atomic_binary_write(target, render, before=before, exclusive=True)


def installed_speech_missing(data, *, manifest=MANIFEST):
    """Check pinned installed voice files without requiring a kit or writing."""
    data=Path(data)
    result={"piper":[],"vosk":[]}
    if data.is_symlink() or getattr(data,"is_junction",lambda: False)():
        raise ValueError("Refusing redirected personal data directory")
    for row in _manifest(manifest):
        name=row["file"]
        if name.startswith("assets/voice/openvoice/"):kind="piper"
        elif name.startswith("assets/voice/vosk-model-small-en-us-0.15/"):kind="vosk"
        else:continue
        relative=name.removeprefix("assets/")
        try:
            target=_contained(data,relative)
            if (not target.is_file() or target.stat().st_size!=row["bytes"]
                    or _digest(target)!=row["sha256"]):
                result[kind].append(relative)
        except (ValueError,OSError):
            result[kind].append(relative)
    return result


def _pinned_distributions_ready(rows):
    """Recognize an already prepared venv by exact verified wheel pins.

    This is a package-readiness check, not a claim that installed code has
    been rehashed. The original kit still has its full hash verification and
    existing destination assets still require exact pinned hashes. The pip
    dependency check runs on every launch. Any ambiguity falls back to the
    existing hash-locked local installer.
    """
    wheels=[Path(row["file"]).name for row in rows if row["file"].startswith("wheels/")]
    if not wheels:return False
    prefix=Path(sys.prefix).resolve()
    for wheel in wheels:
        parts=wheel.removesuffix(".whl").split("-")
        if len(parts)!=5:return False
        name,expected=parts[:2]
        try:
            dist=importlib.metadata.distribution(name.replace("_","-"))
            files=dist.files
            if (dist.version!=expected or not files
                    or not Path(dist.locate_file("")).resolve().is_relative_to(prefix)):
                return False
            # Missing installed files invalidate readiness; generated bytecode
            # is deliberately not required for an offline environment.
            for member in files:
                if str(member).endswith(".pyc"):continue
                candidate=Path(dist.locate_file(member))
                if not candidate.resolve().is_relative_to(prefix) or not candidate.is_file():return False
        except (importlib.metadata.PackageNotFoundError,OSError,ValueError,TypeError):
            return False
    return True


def install(root, data, *, manifest=MANIFEST):
    if not compatible():
        raise RuntimeError("This kit requires 64-bit Windows and CPython 3.13. Use the matching interpreter in a fresh folder.")
    root = Path(root).resolve()
    rows = verify(root, manifest)
    pending = destinations(root, data, rows)
    check=[sys.executable,"-m","pip","--isolated","--disable-pip-version-check","check"]
    ready=_pinned_distributions_ready(rows)
    if ready:
        ready=subprocess.run(check,check=False).returncode==0
    if ready:
        print("Offline kit verified; pinned packages already present and dependency check passed.")
    else:
        print("Offline kit verified. Installing pinned CPU and speech wheels without an index...")
        subprocess.run([sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "install", "--no-index", "--only-binary=:all:", "--require-hashes",
                        "--find-links", str(root / "wheels"), "-r", str(root / LOCK)], check=True)
        subprocess.run(check,check=True)
    install_assets(pending)
    print("Pinned Latin dictionary, Piper voice and Vosk speech assets are ready.")
