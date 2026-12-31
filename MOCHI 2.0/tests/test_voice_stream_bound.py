"""Local voice input forwards exact bounded PCM blocks, never a saved WAV."""
import hashlib
import io
import json
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from mochi_model import voice

def recording(frames):
    out=io.BytesIO()
    with wave.open(out,"wb") as sound:
        sound.setnchannels(1); sound.setsampwidth(2); sound.setframerate(16000)
        sound.writeframes(frames)
    return out.getvalue()

class VoiceStreamBound(unittest.TestCase):
    def test_exact_chunks_and_no_retained_recording(self):
        frames=(bytes(range(256))*8900)[:2_200_002]
        expected=[frames[i:i+8000] for i in range(0,len(frames),8000)]
        chunks=[]
        class Listener:
            def __init__(self,model,rate): self.rate=rate
            def AcceptWaveform(self,chunk):
                chunks.append((len(chunk),hashlib.sha256(chunk).digest()));return False
            def FinalResult(self):return json.dumps({"text":"one dog"})
        fake=types.SimpleNamespace(KaldiRecognizer=Listener,Model=lambda path:object(),SetLogLevel=lambda level:None)
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules,{"vosk":fake}), patch.object(voice,"_model",None):
            (Path(root)/voice.NAME).mkdir()
            self.assertEqual(voice.transcribe(root,recording(frames)),"one dog")
            self.assertEqual(chunks,[(len(x),hashlib.sha256(x).digest()) for x in expected])
            self.assertEqual(sorted(p.name for p in Path(root).iterdir()),[voice.NAME])

    def test_truncated_recording_never_loads_or_calls_recognizer(self):
        raw=recording(b"\x00\x01"*16000)
        long_raw=recording(b"\x00\x01"*800000)
        def forbidden(*args,**kwargs):raise AssertionError("Invalid audio triggered recognition")
        fake=types.SimpleNamespace(KaldiRecognizer=forbidden,Model=forbidden,SetLogLevel=forbidden)
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules,{"vosk":fake}),patch.object(voice,"_model",None):
            (Path(root)/voice.NAME).mkdir()
            for broken in (raw[:-1],raw[:-8000],raw[:44],long_raw[:-1],long_raw[:-16000],long_raw[:44]):
                with self.assertRaisesRegex(ValueError,"incomplete|readable"):
                    voice.transcribe(root,broken)
