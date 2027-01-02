"""Explicit owner-local backups, including optional cold snapshot compression.

The live data directory and the existing dated copy are never modified by
compression. ZIP/DEFLATE is from the standard library. The existing atomic
writer publishes only a verified, space-saving archive; no automatic deletes
or restore/merge into the live profile.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

from mochi.core import atomic_binary_write

_SNAPSHOT = r"data-\d{8}-\d{6}-\d{6}"
_CODE = r"[a-p]{12}"
_COMPRESS = re.compile(rf"compress backup ({_CODE})",re.I)
_VERIFY = re.compile(rf"verify compressed backup ({_CODE})",re.I)
_MANIFEST = "MANIFEST.json"
_CHUNK = 1024 * 1024
_MAX_TOTAL = 2 * 1024**3
_MAX_FILE = 512 * 1024**2
_MAX_ENTRIES = 4096
_MAX_MANIFEST = 2 * 1024**2
_MIN_SAVINGS = .25
_RESERVED = {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}

class NotWorthCompressing(ValueError):
    pass

def archive_readonly_command(text):
    return isinstance(text,str) and (text.strip().casefold()=="list cold backups" or _VERIFY.fullmatch(text.strip()) is not None)


def backup_code(name):
    # A short local selector, not a credential, authorization or trust proof.
    if not re.fullmatch(_SNAPSHOT,name):
        raise ValueError("Invalid dated backup name.")
    digest=hashlib.sha256(name.encode("ascii")).hexdigest()[:12]
    return "".join("abcdefghijklmnop"[int(c,16)] for c in digest)


def _backups(folder):
    _check_directory(folder)
    result={}
    for i,path in enumerate(folder.iterdir()):
        if i>=_MAX_ENTRIES:raise ValueError("Backup catalogue exceeds its bound.")
        archive=path.name.endswith(".zip")
        name=path.name[:-4] if archive else path.name
        if not re.fullmatch(_SNAPSHOT,name):
            continue
        if not _ordinary(path.lstat(),not archive):
            continue
        result.setdefault(name,set()).add("archive" if archive else "copy")
    return result


def _resolve_code(folder,code,kind):
    found=[name for name,kinds in _backups(folder).items() if kind in kinds and backup_code(name)==code.casefold()]
    if len(found)!=1:raise ValueError("Backup selection is absent or ambiguous.")
    return found[0]

def _ordinary(info, directory=False):
    return ((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink==1)
            and not getattr(info,"st_file_attributes",0)&0x400)

def _check_directory(path):
    if not _ordinary(path.lstat(),True):
        raise ValueError("Backup directory must be an ordinary directory, not a link.")

def _portable(relative):
    parts=relative.split("/")
    return (len(relative)<=512 and all(part and part not in (".","..") and not part.endswith((" ","."))
            and part.split(".")[0].upper() not in _RESERVED
            and not any(ord(c)<32 or c in '<>:"|?*\\' for c in part) for part in parts))

def _allowed_relative(relative):
    return (_portable(relative) and not any(part.casefold() in
            {"voice",".mochi-atomic.lock",".mochi-atomic.stage"} for part in relative.split("/")))


def _stamp(info):
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_mode

def _snapshot_files(folder):
    """Inventory a dated copy only; ignore no unexpected content."""
    _check_directory(folder)
    dirs=[];files={};seen=set();total=0
    def add(rel):
        k=rel.casefold()
        if not _allowed_relative(rel) or k in seen or len(seen)>=_MAX_ENTRIES:
            raise ValueError("Backup contains nonportable, duplicate, or excessive paths.")
        seen.add(k)
    for parent,children,names in os.walk(folder,followlinks=False,onerror=lambda err: (_ for _ in ()).throw(err)):
        path=Path(parent)
        _check_directory(path)
        for name in sorted(children):
            p=path/name;rel=p.relative_to(folder).as_posix()
            add(rel);_check_directory(p);dirs.append(rel)
        for name in sorted(names):
            p=path/name;rel=p.relative_to(folder).as_posix()
            add(rel);info=p.lstat()
            if not _ordinary(info) or not 0<=info.st_size<=_MAX_FILE:
                raise ValueError("Backup contains a link, special file or file over the archive bound.")
            total+=info.st_size
            if total>_MAX_TOTAL:raise ValueError("Backup exceeds the cold archive size bound.")
            files[rel]=_stamp(info)
    return tuple(sorted(dirs)),files,total

def _read_file(folder,relative,expected,output=None):
    path=folder.joinpath(*relative.split("/"))
    for parent in (path.parents[i] for i in range(len(relative.split("/")))):
        _check_directory(parent)
    info=path.lstat()
    if not _ordinary(info) or _stamp(info)!=expected:
        raise ValueError("The dated copy changed while being archived.")
    fd=os.open(path,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0))
    digest=hashlib.sha256();size=0
    with os.fdopen(fd,"rb") as handle:
        if not _ordinary(os.fstat(handle.fileno())) or _stamp(os.fstat(handle.fileno()))!=expected:
            raise ValueError("The dated copy changed before it could be read.")
        for chunk in iter(lambda:handle.read(_CHUNK),b""):
            size+=len(chunk)
            if size>expected[2]:raise ValueError("The dated copy changed while being read.")
            digest.update(chunk)
            if output is not None:output.write(chunk)
        if size!=expected[2] or _stamp(os.fstat(handle.fileno()))!=expected or _stamp(path.lstat())!=expected:
            raise ValueError("The dated copy changed during archive creation.")
    return {"path":relative,"bytes":size,"sha256":digest.hexdigest()}

def _digest_file(path,expected):
    digest=hashlib.sha256();size=0
    with path.open("rb") as handle:
        for chunk in iter(lambda:handle.read(_CHUNK),b""):
            size+=len(chunk)
            if size>expected:raise ValueError("Archive grew during checksum verification.")
            digest.update(chunk)
    if size!=expected:raise ValueError("Archive size changed during checksum verification.")
    return digest.hexdigest()


def _unique_json(pairs):
    value={}
    for key,element in pairs:
        if key in value:raise ValueError("Duplicate manifest field.")
        value[key]=element
    return value

def _check_zip_directory(path,size):
    """Bound central-directory memory before ZipFile allocates entry objects.

    Our writer is deliberately below standard ZIP/ZIP64 limits; accept only
    the non-spanned, bounded standard ZIP structure that it produces.
    """
    with path.open("rb") as handle:
        handle.seek(max(0,size-65_557))
        tail=handle.read(65_557)
        marker=tail.rfind(b"PK\x05\x06")
        if marker<0 or len(tail)-marker<22:
            raise ValueError("Missing backup ZIP end record.")
        _,disk,central_disk,on_disk,count,directory_size,directory_offset,comment_size=struct.unpack_from(
            "<4s4H2LH",tail,marker)
        if (disk or central_disk or on_disk!=count or count>_MAX_ENTRIES+2
                or directory_size>4*_MAX_MANIFEST or marker+22+comment_size!=len(tail)
                or directory_offset+directory_size!=size-len(tail)+marker):
            raise ValueError("Unsupported or excessive backup ZIP directory.")


def verify_archive(path,expected_snapshot=None):
    """Bounded local ZIP integrity check; a checksum is not a trust signature."""
    path=Path(path);info=path.lstat()
    if not _ordinary(info) or not 0<info.st_size<=_MAX_TOTAL+_MAX_MANIFEST+_MAX_ENTRIES*2048:
        raise ValueError("Invalid compressed backup.")
    _check_zip_directory(path,info.st_size)
    with zipfile.ZipFile(path,"r") as archive:
        entries=archive.infolist()
        if len(entries)>_MAX_ENTRIES+2:raise ValueError("Too many archive entries.")
        by_name={};folded=set()
        for entry in entries:
            key=entry.filename.casefold()
            mode=entry.external_attr>>16
            if (key in folded or entry.flag_bits&1 or stat.S_ISLNK(mode)
                    or entry.compress_type not in {zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED}
                    or stat.S_IFMT(mode) not in (0,stat.S_IFREG,stat.S_IFDIR)
                    or not 0<=entry.file_size<=_MAX_FILE):
                raise ValueError("Unsafe or duplicate archive entry.")
            folded.add(key);by_name[entry.filename]=entry
        manifest_entry=by_name.get(_MANIFEST)
        if manifest_entry is None or not 0<manifest_entry.file_size<=_MAX_MANIFEST:
            raise ValueError("Missing or excessive backup manifest.")
        manifest=json.loads(archive.read(manifest_entry),object_pairs_hook=_unique_json)
        if (not isinstance(manifest,dict) or set(manifest)!={"format","snapshot","directories","files"}
                or manifest["format"]!="mochi-cold-backup/1" or not isinstance(manifest["snapshot"],str)
                or not re.fullmatch(_SNAPSHOT,manifest["snapshot"],re.I)
                or expected_snapshot is not None and manifest["snapshot"]!=expected_snapshot
                or not isinstance(manifest["files"],list) or not isinstance(manifest["directories"],list)):
            raise ValueError("Invalid backup manifest.")
        expected={"data/",_MANIFEST};paths=set();total=0
        def accept(relative):
            if not isinstance(relative,str) or not _allowed_relative(relative) or relative.casefold() in paths:
                raise ValueError("Invalid or duplicate manifest path.")
            paths.add(relative.casefold())
            if len(paths)>_MAX_ENTRIES:raise ValueError("Too many manifest paths.")
        for directory in manifest["directories"]:
            accept(directory);expected.add("data/"+directory+"/")
        for row in manifest["files"]:
            if (not isinstance(row,dict) or set(row)!={"path","bytes","sha256"} or type(row["bytes"])!=int
                    or not 0<=row["bytes"]<=_MAX_FILE or not isinstance(row["sha256"],str)
                    or not re.fullmatch("[a-f0-9]{64}",row["sha256"])):
                raise ValueError("Invalid file row in backup manifest.")
            accept(row["path"]);name="data/"+row["path"];expected.add(name);total+=row["bytes"]
            if total>_MAX_TOTAL or name not in by_name or by_name[name].file_size!=row["bytes"]:
                raise ValueError("Manifest file size mismatch or archive too large.")
        directories=set(manifest["directories"])
        for relative in [*manifest["directories"],*(row["path"] for row in manifest["files"])]:
            parts=relative.split("/")
            if any("/".join(parts[:i]) not in directories for i in range(1,len(parts))):
                raise ValueError("Manifest has missing directory ancestry.")
        if expected!=set(by_name):raise ValueError("Archive contains unexpected or missing members.")
        for name in expected:
            if name.endswith("/") and (not by_name[name].is_dir() or by_name[name].file_size):
                raise ValueError("Invalid archive directory.")
        for row in manifest["files"]:
            digest=hashlib.sha256();size=0
            with archive.open("data/"+row["path"]) as handle:
                for chunk in iter(lambda:handle.read(_CHUNK),b""):
                    size+=len(chunk)
                    if size>row["bytes"]:raise ValueError("Archive member expanded beyond its manifest.")
                    digest.update(chunk)
            if size!=row["bytes"] or digest.hexdigest()!=row["sha256"]:
                raise ValueError("Backup member failed its content hash.")
    if _stamp(path.lstat())!=_stamp(info):raise ValueError("Backup changed during verification.")
    checksum=_digest_file(path,info.st_size)
    if _stamp(path.lstat())!=_stamp(info):raise ValueError("Backup changed during checksum read.")
    return manifest,total,info.st_size,checksum

def compress_snapshot(folder):
    """Publish one verified ZIP for a stable, already-created dated copy."""
    folder=Path(folder)
    if not re.fullmatch(_SNAPSHOT,folder.name,re.I):
        raise ValueError("Choose an existing dated backup folder.")
    _check_directory(folder.parent)
    target=folder.with_name(folder.name+".zip")
    result={}
    def before():
        directories,files,total=_snapshot_files(folder)
        result.update(directories=directories,files=files,total=total)
        if target.exists() or target.is_symlink():
            manifest,actual,size,checksum=verify_archive(target,folder.name)
            rows=[_read_file(folder,n,files[n]) for n in sorted(files)]
            if (manifest["directories"]!=list(directories) or manifest["files"]!=rows
                    or actual!=total or total<=0 or _snapshot_files(folder)!=(directories,files,total)):
                raise ValueError("An archive with this name already exists but its source differs; it was not overwritten.")
            result.update(size=size,checksum=checksum,reused=True)
            return result
        if shutil.disk_usage(folder.parent).free<total+8*_CHUNK:
            raise ValueError("Not enough free space for a bounded worst-case archive.")
        return None
    def render(handle):
        dirs,files,total=result["directories"],result["files"],result["total"]
        rows=[]
        with zipfile.ZipFile(handle,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            archive.writestr("data/",b"")
            for directory in dirs:archive.writestr("data/"+directory+"/",b"")
            for name in sorted(files):
                with archive.open("data/"+name,"w") as output:
                    rows.append(_read_file(folder,name,files[name],output))
            manifest={"format":"mochi-cold-backup/1","snapshot":folder.name,"directories":list(dirs),"files":rows}
            encoded=(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n").encode("utf-8")
            if len(encoded)>_MAX_MANIFEST:raise ValueError("Backup manifest exceeds its bound.")
            archive.writestr(_MANIFEST,encoded)
        handle.flush()
        # Reuse the existing fixed stage under its atomic write lease.
        stage=folder.parent/".mochi-atomic.stage"
        verified,actual,size,checksum=verify_archive(stage,folder.name)
        if verified!=manifest or actual!=total or _snapshot_files(folder)!=(dirs,files,total):
            raise ValueError("The dated copy or archive changed before verification.")
        if total<=0 or size>total*(1-_MIN_SAVINGS):
            raise NotWorthCompressing("Compression would save less than 25% including archive metadata.")
        result.update(size=size,checksum=checksum,reused=False)
    atomic_binary_write(target,render,before=before,exclusive=True)
    return target,result["total"],result["size"],result["checksum"],result["reused"]

def handle(application, text):
    """Keep the established directory backup; add explicitly requested cold compression."""
    normalized=" ".join(text.lower().split()).rstrip(".!? ")
    compress=_COMPRESS.fullmatch(text.strip())
    verify=_VERIFY.fullmatch(text.strip())
    listing=text.strip().casefold()=="list cold backups"
    if normalized not in ("back up","backup") and not (compress or verify or listing):
        return None
    data=Path(application.runtime.registry_path).resolve().parent
    backups=data.parent/"backups"
    if normalized in ("back up","backup"):
        target=backups/datetime.now().strftime("data-%Y%m%d-%H%M%S-%f")
        stage=None
        try:
            backups.mkdir(parents=True,exist_ok=True)
            _check_directory(backups)
            # A failed or interrupted copy must never have a selectable dated
            # name. Publish only after copytree has completed successfully.
            stage=Path(tempfile.mkdtemp(prefix=".mochi-incomplete-backup-",dir=backups))
            shutil.copytree(data,stage,dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("voice",".mochi-atomic.lock",".mochi-atomic.stage"))
            if target.exists() or target.is_symlink():
                raise FileExistsError("The dated backup destination already exists.")
            stage.rename(target)
        except (OSError,ValueError):
            warning=""
            if stage is not None:
                try:
                    shutil.rmtree(stage)
                except OSError:
                    warning=f" An incomplete staging copy remains outside the backup catalogue: {stage}"
            return ("Backup could not be completed. No new dated backup was published. "
                    "MOCHI did not modify the live data or any older backup."+warning)
        return (f"Saved a copy of my data to: {target}\n"
                f"To create a compact archive of this copy: Compress backup {backup_code(target.name)}\n"
                "To restore it, close MOCHI and put its contents back in the data folder.\n"
                "The copy isn't encrypted, and forgetting something later won't remove it from the copy.")
    if (getattr(application.runtime,"require_operator_sessions",False)
            or getattr(application.runtime,"consent_ledger",None) is not None):
        return "Local compressed backup access is unavailable in strict operator mode."
    try:
        if listing:
            if not backups.exists():return "No dated backups yet."
            rows=[]
            for name,kinds in sorted(_backups(backups).items(),reverse=True)[:20]:
                code=backup_code(name)
                commands=[f"Compress backup {code}"] if "copy" in kinds else []
                if "archive" in kinds:commands.append(f"Verify compressed backup {code}")
                rows.append(name+": "+"; ".join(commands))
            return "\n".join(rows) or "No dated backups yet."
        _check_directory(backups)
        if verify:
            name=_resolve_code(backups,verify[1],"archive")
            manifest,total,size,checksum=verify_archive(backups/(name+".zip"),name)
            return (f"Verified compressed backup {name}.zip: {len(manifest['files'])} exact file hashes, {total:,} original bytes.\n"
                    f"Archive SHA-256: {checksum}\nNo data was restored or changed. Inspect or extract data/ into a separate folder. "
                    "The archive adds no encryption; restoring an older copy can recover information you later forgot.")
        name=_resolve_code(backups,compress[1],"copy")
        path,total,size,checksum,reused=compress_snapshot(backups/name)
        action="Already verified; no new copy written" if reused else "Saved a compact verified backup"
        return (f"{action}: {path.name}\n{total:,} original bytes → {size:,} archive bytes ({100*(1-size/total):.1f}% saved).\n"
                f"Archive SHA-256: {checksum}\nTo recheck: Verify compressed backup {backup_code(name)}\nThe original dated copy and live data are unchanged. This archive is not extra encryption. "
                "Extract data/ into a separate folder; close MOCHI before any manual restore. Old copies can contain later-forgotten notes.")
    except NotWorthCompressing as exc:
        return f"{exc} No archive was published. The original dated backup is unchanged."
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile,RuntimeError,OverflowError,EOFError,zlib.error,struct.error):
        return "Compressed backup could not be verified or completed. MOCHI did not overwrite the original dated copy or live data."
