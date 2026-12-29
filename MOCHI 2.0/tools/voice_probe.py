"""Optional offline clarity probe using the owner's already-installed Vosk model.

Usage: python tools/voice_probe.py PATH_TO_VOICE_DATA
No setup, download, playback or provider calls. Reports recognition errors
rather than pretending a valid WAV proves intelligibility.
"""
from __future__ import annotations

import argparse
import io
import re
import struct
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mochi_model import formant, voice

PHRASES = (
    formant.DEMO,
    "What is the name of my dog?",
    "I like coffee in the morning.",
    "The quick brown fox jumps over the lazy dog.",
    "I can remember what you tell me.",
)


def resample(raw):
    """The recognizer gets 16 kHz mono, just as it does from the browser."""
    with wave.open(io.BytesIO(raw)) as src:
        rate = src.getframerate()
        samples = [p[0] for p in struct.iter_unpack("<h", src.readframes(src.getnframes()))]
    out = io.BytesIO()
    converted = bytearray()
    for i in range(round(len(samples) * 16000 / rate)):
        at = i * rate / 16000
        k = min(int(at), len(samples)-1)
        fraction = at - k
        sample = round(samples[k] * (1 - fraction) + samples[min(k+1, len(samples)-1)] * fraction)
        converted.extend(struct.pack("<h", sample))
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(converted)
    return out.getvalue()


def words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower())


def distance(expected, observed):
    row = list(range(len(observed) + 1))
    for i, x in enumerate(expected, 1):
        following = [i]
        for j, y in enumerate(observed, 1):
            following.append(min(row[j]+1, following[-1]+1, row[j-1]+(x != y)))
        row = following
    return row[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("voice_data", type=Path, help="Directory above the installed Vosk model")
    args = parser.parse_args()
    if not voice.ready(args.voice_data):
        parser.error("Install microphone recognition first; this probe does not download anything.")
    errors = count = 0
    for phrase in PHRASES:
        text = voice.transcribe(args.voice_data, resample(formant.synthesize(phrase)))
        expected = words(phrase)
        errors += distance(expected, words(text))
        count += len(expected)
        print("Said: ", phrase, "\nHeard:", text or "(no words recognized)", flush=True)
    print(f"Word error rate: {100 * errors / count:.1f}% ({errors} edits across {count} reference words).")
    print("Diagnostic only: Vosk recognizes human speech, not a calibrated human-listening test.")


if __name__ == "__main__":
    main()
