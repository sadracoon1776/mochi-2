"""Speech to text on this computer, using Vosk. The audio never leaves it.

Reading replies aloud happens in the chat page, with the voices Windows already has.
"""
import io
import json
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
    return " ".join(p for p in parts if p)
