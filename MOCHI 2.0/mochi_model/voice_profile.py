"""Measure offline MOCHI speech on the actual computer, without saving audio.

Run from MOCHI 2.0: python -m mochi_model.voice_profile
To test the preferred installed Piper voice:
python -m mochi_model.voice_profile --engine piper --data data
No model files or packages are downloaded; speech uses fixed synthetic text.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import statistics
import sys
import time
import wave
from pathlib import Path

from . import formant, neural_voice


PHRASES = (
    "Hello, I'm Mochi. What shall we learn today?",
    "I think the answer is yes. Let's take the next step, carefully.",
    "Are you ready? Good! I will start now.",
)


def _peak_rss_bytes() -> int | None:
    """Peak process resident memory, not whole-machine available RAM."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        *[(name, ctypes.c_size_t) for name in (
                            "PeakWorkingSetSize", "WorkingSetSize",
                            "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                            "PagefileUsage", "PeakPagefileUsage")]]
        try:
            get_process = ctypes.windll.kernel32.GetCurrentProcess
            get_process.restype = wintypes.HANDLE
            get_info = ctypes.windll.psapi.GetProcessMemoryInfo
            get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            counters = Counters()
            counters.cb = ctypes.sizeof(counters)
            if get_info(get_process(), ctypes.byref(counters), counters.cb):
                return int(counters.PeakWorkingSetSize)
        except (OSError, AttributeError):
            return None
        return None
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value if sys.platform == "darwin" else value * 1024)
    except (ImportError, OSError, ValueError):
        return None


def profile(engine="formant", *, repeats=3, data=Path("data")) -> dict:
    if engine not in {"formant", "piper", "openvoice"} or type(repeats) is not int or not 1 <= repeats <= 10:
        raise ValueError("Select a local voice and one to ten warm repetitions.")
    peak_before = _peak_rss_bytes()
    observations = []
    # Cold first render includes lazy loading. Following repetitions reuse the
    # loaded model/lexicon. The fixed phrases are all less than 180 characters.
    for repetition in range(repeats + 1):
        for phrase_index, phrase in enumerate(PHRASES):
            wall_start, cpu_start = time.perf_counter(), time.process_time()
            if engine == "formant":
                raw = formant.synthesize(phrase)
            else:
                raw = neural_voice.synthesize(neural_voice.directory_for(data), phrase, engine=engine)
            cpu_seconds = time.process_time() - cpu_start
            wall_seconds = time.perf_counter() - wall_start
            with wave.open(io.BytesIO(raw)) as sound:
                audio_seconds = sound.getnframes() / sound.getframerate()
                if audio_seconds <= 0:
                    raise ValueError("Speech profiler received an empty recording.")
            observations.append({"repetition": repetition, "phrase": phrase_index + 1,
                                 "wall_seconds": round(wall_seconds, 6),
                                 "cpu_seconds": round(cpu_seconds, 6),
                                 "audio_seconds": round(audio_seconds, 6),
                                 "real_time_factor": round(wall_seconds / audio_seconds, 6)})
    warm = [record for record in observations if record["repetition"]]
    return {"engine": engine, "platform": platform.system(), "python": platform.python_version(),
            "logical_cpus": os.cpu_count(),
            "process_peak_rss_before_bytes": peak_before, "process_peak_rss_after_bytes": _peak_rss_bytes(),
            "first_render": observations[0],
            "warm_median_wall_seconds": round(statistics.median(r["wall_seconds"] for r in warm), 6),
            "warm_median_cpu_seconds": round(statistics.median(r["cpu_seconds"] for r in warm), 6),
            "warm_median_real_time_factor": round(statistics.median(r["real_time_factor"] for r in warm), 6),
            "observations": observations,
            "scope": "Speech process only. No claim about full app, other hardware or microphone quality."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["formant", "piper", "openvoice"], default="formant")
    parser.add_argument("--repeats", default=3, type=int)
    parser.add_argument("--data", default=Path("data"), type=Path, help="Existing local application data directory")
    args = parser.parse_args()
    try:
        print(json.dumps(profile(args.engine, repeats=args.repeats, data=args.data), indent=2))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
