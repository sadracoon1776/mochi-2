"""Speech to text on this computer, using Vosk. The audio never leaves it.

Reading replies aloud happens in the chat page, with the voices Windows already has.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import wave
import zipfile
from pathlib import Path

NAME = "vosk-model-small-en-us-0.15"  # English, about 40 MB
URL = f"https://alphacephei.com/vosk/models/{NAME}.zip"
_model = None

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
    subprocess.run([sys.executable, "-m", "pip", "install", "vosk==0.3.45"], check=True)
    target = Path(data)
    if not (target / NAME).is_dir():
        target.mkdir(parents=True, exist_ok=True)
        archive, unpacked = target / "voice.zip", target / "voice.tmp"
        with urllib.request.urlopen(URL, timeout=60) as response, open(archive, "wb") as out:
            shutil.copyfileobj(response, out)
        shutil.rmtree(unpacked, ignore_errors=True)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(unpacked)
        (unpacked / NAME).replace(target / NAME)  # only a complete model gets the real name
        shutil.rmtree(unpacked, ignore_errors=True)
        archive.unlink()


def transcribe(data, audio):
    """Turn a 16-bit mono WAV recording into text."""
    global _model
    if not ready(data):
        raise ValueError("Voice isn't set up yet. Type: set up voice")
    import vosk
    try:
        with wave.open(io.BytesIO(audio)) as sound:
            if sound.getnchannels() != 1 or sound.getsampwidth() != 2:
                raise ValueError("The recording must be 16-bit mono.")
            rate, frames = sound.getframerate(), sound.readframes(sound.getnframes())
    except (wave.Error, EOFError):
        raise ValueError("That wasn't a readable recording.")
    if _model is None:
        vosk.SetLogLevel(-1)
        _model = vosk.Model(str(Path(data) / NAME))
    listener = vosk.KaldiRecognizer(_model, rate)
    parts = []
    for start in range(0, len(frames), 8000):
        if listener.AcceptWaveform(frames[start:start + 8000]):
            parts.append(json.loads(listener.Result()).get("text", ""))
    parts.append(json.loads(listener.FinalResult()).get("text", ""))
    return numbers(" ".join(p for p in parts if p))
