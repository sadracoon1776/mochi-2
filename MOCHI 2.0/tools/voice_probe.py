"""Optional offline clarity probe using the owner's already-installed Vosk model.

Usage: python tools/voice_probe.py PATH_TO_VOICE_DATA
No setup, download, playback or provider calls. Reports recognition errors
rather than pretending a valid WAV proves intelligibility.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import struct
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mochi_model import formant, voice, voice_identity as identity

PHRASES = (
    formant.DEMO,
    "What is the name of my dog?",
    "I like coffee in the morning.",
    "The quick brown fox jumps over the lazy dog.",
    "I can remember what you tell me.",
)
ADDITIONAL = (
    "Please open the window and turn on the light.",
    "The blue notebook is on the kitchen table.",
    "I enjoy reading stories before bedtime.",
)
INDEPENDENT = (
    "The weather is cold but the house is warm.",
    "Would you like me to explain that again?",
    "Our little garden has flowers and vegetables.",
)
PROBE_SETS = {"original": PHRASES, "additional": ADDITIONAL, "independent": INDEPENDENT}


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
    parser.add_argument("--set", choices=(*PROBE_SETS, "all"), default="original")
    parser.add_argument("--pitch", type=float)
    parser.add_argument("--rate", type=float)
    parser.add_argument("--profile-file", type=Path, help="Optional portable profile with a reference pulse")
    for key, label, low, high, *_ in identity.CONTROLS:
        parser.add_argument("--" + key.replace("_", "-"), type=float, help=f"{label} ({low} to {high})")
    args = parser.parse_args()
    profile, pulse = {}, None
    pitch, rate = formant.DEFAULT_PITCH, formant.DEFAULT_RATE
    if args.profile_file:
        if args.profile_file.stat().st_size > identity.PROFILE_LIMIT:
            parser.error("Voice profile exceeds the size limit.")
        document = json.loads(args.profile_file.read_text(encoding="utf-8-sig"))
        profile = identity.validated_document(document)
        pitch, rate = profile.pop("pitch"), profile.pop("rate")
        pulse = document.get("excitation")
    profile.update({key: getattr(args, key) for key, *_ in identity.CONTROLS if getattr(args, key) is not None})
    if args.pitch is not None:
        pitch = args.pitch
    if args.rate is not None:
        rate = args.rate
    if not voice.ready(args.voice_data):
        parser.error("Install microphone recognition first; this probe does not download anything.")
    selected = PROBE_SETS.items() if args.set == "all" else [(args.set, PROBE_SETS[args.set])]
    for group, phrases in selected:
        errors = count = 0
        for phrase in phrases:
            rendered = formant.synthesize(phrase, pitch=pitch, rate=rate, profile=profile, excitation=pulse)
            text = voice.transcribe(args.voice_data, resample(rendered))
            expected = words(phrase)
            errors += distance(expected, words(text))
            count += len(expected)
            print("Said: ", phrase, "\nHeard:", text or "(no words recognized)", flush=True)
        print(f"{group} word error rate: {100 * errors / count:.1f}% ({errors} edits across {count} reference words).")
    print("Diagnostic only: Vosk recognizes human speech, not a calibrated human-listening test.")


if __name__ == "__main__":
    main()
