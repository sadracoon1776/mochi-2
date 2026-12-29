"""Offline calibration of an original MOCHI oscillator from owner-supplied WAVs.

Requires optional local analysis dependencies: numpy, scipy, praat-parselmouth.
No networking, provider, downloaded voice model, word alignment, or sample
bank. Only one pitch-normalized, robustly averaged period and owner-chosen
acoustic settings are written to a private portable voice profile.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mochi_model import voice_identity as identity

MAX_BYTES = 25_000_000
MAX_SECONDS = 60
RATE = 22050


def calibrate(paths, *, min_voiced_pitch=125, max_voiced_pitch=680):
    """Analyze bounded PCM clips and aggregate aligned inverse-filtered cycles."""
    try:
        import numpy as np
        import parselmouth
        from scipy.io import wavfile
        from scipy.linalg import solve_toeplitz
        from scipy.ndimage import gaussian_filter1d
        from scipy.signal import lfilter, resample_poly
    except ImportError as exc:
        raise RuntimeError("Calibration needs numpy, scipy and praat-parselmouth installed locally.") from exc
    if not 1 <= len(paths) <= 4:
        raise ValueError("Provide one to four short vocal WAV clips.")
    if not 85 <= min_voiced_pitch < max_voiced_pitch <= 700:
        raise ValueError("Calibration pitch bounds must be within 85–700 Hz.")
    periods = []
    counts = []
    for path in paths:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise ValueError("Each input must be a local WAV file under 25 MB.")
        sr, raw = wavfile.read(path)
        if sr < 8000 or sr > 96000 or len(raw) < sr or len(raw) > sr * MAX_SECONDS:
            raise ValueError("Use 1–60 second vocal clips at 8–96 kHz.")
        if raw.ndim > 2 or (raw.ndim == 2 and not 1 <= raw.shape[1] <= 2):
            raise ValueError("Calibration supports mono or stereo WAVs.")
        original_type = raw.dtype
        x = raw.astype(np.float64)
        if np.issubdtype(original_type, np.integer):
            info = np.iinfo(original_type)
            if info.min == 0:
                middle = (info.max + 1) / 2
                x = (x - middle) / middle
            else:
                x = x / max(abs(info.min), info.max)
        elif not np.issubdtype(original_type, np.floating):
            raise ValueError("Calibration requires PCM audio.")
        if not np.isfinite(x).all():
            raise ValueError("Audio contains nonfinite values.")
        if x.ndim == 2:
            x = x.mean(axis=1)
        if sr != RATE:
            d = math.gcd(sr, RATE)
            x = resample_poly(x, RATE//d, sr//d)
            sr = RATE
        if not np.max(np.abs(x)) > .005:
            raise ValueError("Clip is too quiet or silent.")
        sound = parselmouth.Sound(x, sampling_frequency=sr)
        pitch = sound.to_pitch_ac(time_step=.015, pitch_floor=min(125, min_voiced_pitch),
                                  pitch_ceiling=min(750, max_voiced_pitch+70))
        f = pitch.selected_array["frequency"]
        strength = pitch.selected_array["strength"]
        before = len(periods)
        for when, hz, certainty in zip(pitch.xs(), f, strength):
            if not min_voiced_pitch <= hz <= max_voiced_pitch or certainty <= .75:
                continue
            period = sr/hz
            center = int(when*sr)
            half = int(.030*sr)
            if center-half < 0 or center+half >= len(x):
                continue
            frame = x[center-half:center+half]
            if np.sqrt(np.mean(frame**2)) < .01:
                continue
            # LPC inverse-filtering removes an estimate of the resonant tract.
            emphasized = lfilter([1, -.94], [1], frame)
            windowed = emphasized * np.hamming(len(emphasized))
            order = 20
            ac = np.correlate(windowed, windowed, "full")[len(windowed)-1:len(windowed)+order]
            if ac[0] < 1e-7:
                continue
            try:
                a = solve_toeplitz((ac[:order], ac[:order]), -ac[1:order+1])
            except (ValueError, np.linalg.LinAlgError):
                continue
            residual = lfilter(np.r_[1,a], [1], emphasized)
            middle = len(residual)//2
            candidates = np.arange(int(middle-period/2), int(middle+period/2))
            peak = candidates[np.argmax(np.abs(residual[candidates]))]
            if peak-int(period) < 0 or peak+int(period) >= len(residual):
                continue
            positions = peak-period*.18+np.arange(identity.EXCITATION_SIZE)*period/identity.EXCITATION_SIZE
            cycle = np.interp(positions, np.arange(len(residual)), residual)
            cycle *= np.sign(residual[peak])
            cycle -= cycle.mean()
            amplitude = np.max(np.abs(cycle))
            if amplitude < 1e-6:
                continue
            periods.append(cycle/amplitude)
        counts.append(len(periods)-before)
    if len(periods) < 20:
        raise ValueError("Not enough reliable voiced periods; provide clearer vocal-only clips.")
    pulse = np.median(np.stack(periods), axis=0)
    pulse = gaussian_filter1d(pulse, .8, mode="wrap")
    pulse -= pulse.mean()
    peak = np.max(np.abs(pulse))
    if peak < 1e-6:
        raise ValueError("Reference periods did not produce a usable excitation.")
    pulse /= peak
    pulse = np.roll(pulse, -int(np.argmax(pulse)))
    values = [round(float(value),6) for value in pulse]
    identity.validated_excitation(values)
    return values, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clips", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--min-voiced-pitch", type=float, default=125)
    parser.add_argument("--max-voiced-pitch", type=float, default=680)
    parser.add_argument("--pitch", type=float, default=identity.DEFAULT_PITCH)
    parser.add_argument("--rate", type=float, default=identity.DEFAULT_RATE)
    for key, label, low, high, *_ in identity.CONTROLS:
        parser.add_argument("--"+key.replace("_","-"), type=float, help=f"{label} ({low}–{high})")
    args = parser.parse_args()
    try:
        pulse, counts = calibrate(args.clips,min_voiced_pitch=args.min_voiced_pitch,
                                  max_voiced_pitch=args.max_voiced_pitch)
        settings = {key:getattr(args,key) for key,*_ in identity.CONTROLS if getattr(args,key) is not None}
        document = identity.profile_document(pitch=args.pitch,rate=args.rate,profile=settings,excitation=pulse)
        encoded = json.dumps(document,indent=2)+"\n"
        if len(encoded.encode("utf-8")) > identity.PROFILE_LIMIT:
            raise ValueError("Profile exceeds the permitted file size.")
        args.out.write_text(encoded,encoding="utf-8")
        print(f"Aggregated {sum(counts)} voiced periods across {len(counts)} clips; wrote {args.out}.")
        print("Only an aggregate periodic excitation and numeric settings were saved; no source phrases or pitch timeline.")
    except (RuntimeError,ValueError,OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
