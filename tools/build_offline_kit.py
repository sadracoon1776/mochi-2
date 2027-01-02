"""Combine a clean runtime archive and the exact private Windows offline payload.

The input kit must be the reviewed manifest's exact wheels and assets. This is
a personal installation archive, never a signed updater or public release.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"MOCHI 2.0"))
from mochi_model import offline_bundle, reference_preflight as references

PREFIX="MOCHI-export/MOCHI 2.0/"
MANIFEST=PREFIX+"mochi_model/offline_install_manifest.json"

README="""MOCHI 2.0 — personal Windows x64 offline installation kit
========================================================
Extract this entire archive to a normal local NTFS folder; do not run it from inside the ZIP.

1. If needed, use the supplied official Python 3.13.16 x64 installer and Microsoft
   Visual C++ x64 redistributable in MOCHI 2.0/offline-kit/prerequisites/.
   In Windows, inspect each EXE's Digital Signatures tab or Get-AuthenticodeSignature.
   The Python EXE checksum matches Python.org; the VC redistributable came from
   Microsoft's official download link. Never run an invalidly signed EXE.
   Keep Python's launcher, pip and venv features selected.
2. Open MOCHI 2.0/MOCHI.bat with no arguments. It detects the offline kit,
   creates its own virtual environment, verifies every pinned file, installs
   all 30 wheels without an index, and copies the verified reference/voice assets.
   Setup remains visible. After the offline local server reports ready, the
   browser opens and the command window closes. Subsequent runs check the
   same pinned assets and packages without reinstalling a prepared environment.
   No network or privileged installer is started automatically. On a previously
   installed different Python version use a fresh folder; never wipe personal data.
   Keep the kit available; it includes Piper Amy Medium and Vosk. Missing signed
   prerequisites should be installed manually from step 1, then retry.
3. Try Latin dictionary: puella, Define apple, and the microphone and speaker.
   Use the interface Quit control (if present) or MOCHI.bat --stop-background
   to stop only this installation's background worker before UPDATE.bat.
   UPDATE.bat stays separate and accepts only signed update archives.
   Keep the kit folder for one-click verified offline boot, or move it aside after
   installation and use MOCHI.bat --offline for the foreground diagnostic mode.
   If the background launch fails, the command window remains visible; its
   capped startup-only diagnostic is in MOCHI 2.0/.mochi-background/startup.log.
   Optional Ollama: with internet, run MOCHI.bat --setup-all once to prepare
   Ollama and its starter model; afterwards use MOCHI.bat --local-ollama.
   This personal kit does not redistribute Ollama or its model weights.

This is a private personal-use preparation, not a public distribution of
third-party speech weights. The Amy model card is bundled; its training-data
commercial redistribution rights are not established. Do not publish this
personal kit as a GitHub release. The separate app-only update archive does
not include the wheelhouse, prerequisite EXEs or speech weights.

Sources and attribution:
Python: https://www.python.org/downloads/release/python-31316/
Microsoft VC runtime: https://aka.ms/vc14/vc_redist.x64.exe
CPU PyTorch wheels: https://download.pytorch.org/whl/cpu
Other wheels: https://pypi.org/ (srt 3.5.3 built from its source distribution)
Piper: https://github.com/OHF-Voice/piper1-gpl (package 1.9.3)
Piper Amy: https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/en/en_US/amy/medium
Vosk small English: https://alphacephei.com/vosk/models (Apache-2.0)
Lewis & Short Latin reference: Perseus Digital Library, CC BY-SA 4.0
(see offline-kit/assets/reference/LEWIS-SHORT-ATTRIBUTION.txt).
Wheel license notices are retained inside the original wheels.
The archive needs about 2 GB free for extraction and installed dependencies.
Actual Windows installation on the target machine remains to be verified.
"""

def build(source: Path, kit: Path, output: Path):
    if output.exists():
        raise FileExistsError(output)
    rows=offline_bundle.verify(kit)
    temporary=output.with_name(output.name+".partial")
    with zipfile.ZipFile(source) as src:
        if src.read(MANIFEST)!=offline_bundle.MANIFEST.read_bytes():
            raise ValueError("Source archive and kit manifest do not match")
        classics_name=PREFIX+references.CLASSICS_PATH
        preflight_name=PREFIX+references.PREFLIGHT_PATH
        italian_name=PREFIX+references.ITALIAN_PATH
        # The books live in the runtime source, not the personal data/wheel
        # payload. Verify the required unique pin before creating the kit.
        for name,limit in ((classics_name,references.CLASSICS_ROW[0]),(italian_name,references.ITALIAN_ROW[0]),(preflight_name,100_000)):
            entries=[entry for entry in src.infolist() if entry.filename==name]
            if len(entries)!=1 or not 0<entries[0].file_size<=limit:
                raise ValueError("Missing, duplicated or oversized Academy classics source: "+name)
        if references.italian_code_pin(src.read(preflight_name))!=references.ITALIAN_ROW:
            raise ValueError("Offline source Italian Academy code pin differs.")
        references.verify_bytes(references.ITALIAN_PATH,src.read(italian_name),references.ITALIAN_ROW)
        if references.classics_code_pin(src.read(preflight_name))!=references.CLASSICS_ROW:
            raise ValueError("Offline source Academy classics code pin differs.")
        references.verify_bytes(references.CLASSICS_PATH,src.read(classics_name),references.CLASSICS_ROW)
        with zipfile.ZipFile(temporary,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as out:
            seen=set()
            for info in src.infolist():
                p=PurePosixPath(info.filename)
                if (p.is_absolute() or ".." in p.parts or not info.filename.startswith("MOCHI-export/")
                        or "\\" in info.filename or info.filename in seen or "offline-kit" in p.parts):
                    raise ValueError("Invalid or duplicate export member")
                seen.add(info.filename)
                with src.open(info) as f,out.open(info,"w") as d:
                    shutil.copyfileobj(f,d)
            for row in rows:
                out.write(kit/row["file"],PREFIX+"offline-kit/"+row["file"])
            out.writestr("MOCHI-export/OFFLINE-KIT-README.txt",README)
    with zipfile.ZipFile(temporary) as z:
        if z.testzip() is not None:
            raise ValueError("Output kit CRC verification failed")
    temporary.replace(output)
    h=hashlib.sha256()
    with output.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return {"file":str(output),"bytes":output.stat().st_size,"sha256":h.hexdigest(),"verified_kit_files":len(rows)}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    print(build(a.source,a.kit,a.output))
