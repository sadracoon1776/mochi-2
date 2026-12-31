"""Speech to text on this computer, using Vosk. The audio never leaves it.

Reading replies aloud is separate: formant.py synthesizes MOCHI’s original voice.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import wave
import zipfile
from pathlib import Path

NAME = "vosk-model-small-en-us-0.15"  # English, about 40 MB
URL = f"https://alphacephei.com/vosk/models/{NAME}.zip"
_model = None
_model_path = None
_model_lock = threading.Lock()
MAX_RECORDING_BYTES = 2_500_000
MAX_RECORDING_SECONDS = 80

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen").split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
NUMBER = (rf"(?:(?:{'|'.join(TENS)})(?: (?:{'|'.join(ONES[1:10])}))?|{'|'.join(sorted(ONES, key=len, reverse=True))})\b")
SIGNS = r"(?:plus|minus|times|multiplied by|divided by)"


def numbers(text):
    """Speech comes out in words. Use digits where a command or a sum needs them."""
    def digits(found):
        return str(sum(ONES.index(w) if w in ONES else 20 + 10 * TENS.index(w) for w in found.group(0).split()))

    after = r"(?:(?<=\bdocument )|(?<=\bfact )|(?<=\bsource )|(?<=\bcase )|(?<=\baccept )|(?<=\breject )|(?<=\bfact from )|(?<=\bobjective )|(?<=\bdone )|(?<=\bblocked ))"
    text = re.sub(rf"{after}\b{NUMBER}", digits, text)
    return re.sub(rf"\b{NUMBER}(?= {SIGNS} {NUMBER})|(?:(?<=plus )|(?<=minus )|(?<=times )|(?<=by ))\b{NUMBER}",
                  lambda f: digits(f) if re.search(rf"{NUMBER} {SIGNS} {NUMBER}", text) else f.group(0), text)


def ready(data):
    try:
        import vosk  # noqa: F401
    except ImportError:
        return False
    return (Path(data) / NAME).is_dir()


def setup(data):
    """Install the recognizer and download its English model. Run only when asked."""
    if os.environ.get("MOCHI_OFFLINE_LOCK", "").strip() == "1":
        raise ValueError("Offline lock is active; Vosk setup downloads are disabled.")
    # A working recognizer does not need another installation or download.
    if ready(data):
        return
    subprocess.run([sys.executable, "-m", "pip", "install", "vosk==0.3.45"], check=True)
    target = Path(data)
    if not (target / NAME).is_dir():
        target.mkdir(parents=True, exist_ok=True)
        # The same checked model assets that the offline kit already trusts.
        # Extract only exact pinned filenames into a disposable directory;
        # never execute or restore untrusted ZIP paths or replace personal data.
        from . import offline_bundle
        prefix = "assets/voice/" + NAME + "/"
        expected = {row["file"].removeprefix("assets/voice/"): row
                    for row in offline_bundle._manifest() if row["file"].startswith(prefix)}
        if not expected:
            raise ValueError("No pinned Vosk model files were found.")
        with tempfile.TemporaryDirectory(prefix=".vosk-setup-", dir=target) as temp:
            folder = Path(temp)
            archive = folder / "voice.zip"
            received = 0
            with urllib.request.urlopen(URL, timeout=60) as response, archive.open("wb") as out:
                while block := response.read(1024 * 1024):
                    received += len(block)
                    if received > 80 * 1024 * 1024:
                        raise ValueError("Vosk archive exceeds its download limit.")
                    out.write(block)
            with zipfile.ZipFile(archive) as bundle:
                files = [info for info in bundle.infolist() if not info.is_dir()]
                if len(files) != len(expected) or {info.filename for info in files} != set(expected):
                    raise ValueError("Unexpected or missing Vosk archive files.")
                for info in files:
                    row = expected[info.filename]
                    if info.file_size != row["bytes"]:
                        raise ValueError("Vosk file size differs from the pinned manifest.")
                    output = folder.joinpath(*info.filename.split("/"))
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(info) as source, output.open("xb") as out:
                        shutil.copyfileobj(source, out, length=1024 * 1024)
                    if offline_bundle._digest(output) != row["sha256"]:
                        raise ValueError("Vosk file failed its pinned integrity check.")
            if (target / NAME).exists():
                raise ValueError("The recognizer directory appeared during setup; not replacing it.")
            (folder / NAME).rename(target / NAME)



def transcribe(data, audio):
    """Turn a 16-bit mono WAV recording into text."""
    global _model, _model_path
    if not ready(data):
        raise ValueError("Voice isn't set up yet. Type: set up voice")
    if not isinstance(audio, bytes) or not 0 < len(audio) <= MAX_RECORDING_BYTES:
        raise ValueError("That recording is empty or too large.")
    import vosk
    try:
        with wave.open(io.BytesIO(audio)) as sound:
            if sound.getnchannels() != 1 or sound.getsampwidth() != 2:
                raise ValueError("The recording must be 16-bit mono.")
            rate, count = sound.getframerate(), sound.getnframes()
            if not 8000 <= rate <= 48000 or not 0 < count <= rate * MAX_RECORDING_SECONDS:
                raise ValueError("The recording must be 8–48 kHz and at most 80 seconds.")
            frames = sound.readframes(count)
            if len(frames) != count * 2:
                raise ValueError("That recording is incomplete.")
    except (wave.Error, EOFError):
        raise ValueError("That wasn't a readable recording.")
    # Vosk model initialization is expensive. Parallel requests share one
    # model per selected model directory, but each recording gets an
    # independent recognizer. Loading for a different store cannot silently
    # reuse a stale model. Keep a local strong reference while recognizing.
    path = (Path(data) / NAME).resolve()
    with _model_lock:
        if _model is None or _model_path != path:
            vosk.SetLogLevel(-1)
            try:
                model = vosk.Model(str(path))
            except Exception as error:
                raise ValueError("Could not load the local Vosk model; check its installed files.") from error
            _model, _model_path = model, path
        model = _model
    listener = vosk.KaldiRecognizer(model, rate)
    parts = []
    for start in range(0, len(frames), 8000):
        if listener.AcceptWaveform(frames[start:start + 8000]):
            parts.append(json.loads(listener.Result()).get("text", ""))
    parts.append(json.loads(listener.FinalResult()).get("text", ""))
    return numbers(" ".join(p for p in parts if p))
