"""MOCHI Voice Identity 1.0: bounded, independent acoustic controls.

These are handmade speech-engine parameters, not Vocaloid/Synthesizer V
voicebank values. One profile controls the same oscillators for every mood.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

NAME = "MOCHI Voice Identity 1.0"
PROFILE_FORMAT = "mochi-voice-profile/2"
LEGACY_PROFILE_FORMAT = "mochi-voice-profile/1"
LEGACY_NEW_CONTROLS = ("syllable_lilt", "jitter_percent", "shimmer_percent")
EXCITATION_SIZE = 128
PROFILE_LIMIT = 8192
DEFAULT_PITCH = 175
DEFAULT_RATE = 1.0
PITCH_MIN, PITCH_MAX = 100, 360
RATE_MIN, RATE_MAX = 0.75, 1.3


@dataclass(frozen=True)
class VoiceIdentity:
    voice_depth: float = .90
    feminine_resonance: float = .65
    breathiness: float = .12
    vocal_weight: float = .65
    pitch_expression: float = .42
    emotional_intensity: float = .35
    glottal_fry: float = .08
    brightness: float = .55
    upper_formant_presence: float = 0.
    syllable_lilt: float = 0.
    jitter_percent: float = 0.
    shimmer_percent: float = 0.


DEFAULT = VoiceIdentity()
# Labels, explicit ranges and steps are used by both the API and the UI.
# The formant-scale knob has a different (non-normalized) numeric unit.
CONTROLS = (
    ("voice_depth", "Formant scale", .86, 1.05, .01, "×"),
    ("feminine_resonance", "Feminine resonance", 0, 1, .01, ""),
    ("breathiness", "Breathiness", 0, 1, .01, ""),
    ("vocal_weight", "Vocal weight", 0, 1, .01, ""),
    ("pitch_expression", "Pitch expression", 0, 1, .01, ""),
    ("emotional_intensity", "Emotional intensity", 0, 1, .01, ""),
    ("glottal_fry", "Subtle glottal fry", 0, 1, .01, ""),
    ("brightness", "Brightness", 0, 1, .01, ""),
    ("upper_formant_presence", "Upper-formant presence", 0, 1, .01, ""),
    ("syllable_lilt", "Syllable lilt", 0, 1, .01, ""),
    ("jitter_percent", "Cycle jitter", 0, 4, .1, "%"),
    ("shimmer_percent", "Cycle shimmer", 0, 15, .5, "%"),
)


def validated_profile(profile=None):
    """Accept only finite numeric owner settings, never model-supplied commands."""
    if profile is None:
        return DEFAULT
    if not isinstance(profile, dict):
        raise ValueError("Voice profile must be an object of acoustic settings.")
    bounds = {key: (low, high) for key, _, low, high, _, _ in CONTROLS}
    if set(profile) - set(bounds):
        raise ValueError("Unknown voice profile setting.")
    values = {}
    for key, value in profile.items():
        low, high = bounds[key]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}.")
        values[key] = float(value)
    return VoiceIdentity(**values)


def ui_spec():
    """Single source of truth for UI, API and reset-to-identity defaults."""
    result = [
        {"key": "pitch", "label": "Pitch", "min": PITCH_MIN, "max": PITCH_MAX,
         "step": 5, "suffix": " Hz", "default": DEFAULT_PITCH},
        {"key": "rate", "label": "Speed", "min": RATE_MIN, "max": RATE_MAX,
         "step": .05, "suffix": "×", "default": DEFAULT_RATE},
    ]
    for key, label, low, high, step, suffix in CONTROLS:
        result.append({"key": key, "label": label, "min": low, "max": high,
                       "step": step, "suffix": suffix, "default": getattr(DEFAULT, key)})
    return {"name": NAME, "controls": result, "file_format": PROFILE_FORMAT,
            "legacy_file_format": LEGACY_PROFILE_FORMAT, "file_limit": PROFILE_LIMIT,
            "excitation_size": EXCITATION_SIZE, "legacy_missing_controls": list(LEGACY_NEW_CONTROLS)}


def validated_excitation(pulse):
    """One bounded, zero-DC periodic glottal template (not a recording or phrase)."""
    if pulse is None:
        return None
    if not isinstance(pulse, (list, tuple)) or len(pulse) != EXCITATION_SIZE:
        raise ValueError("Reference excitation must contain exactly 128 numeric values.")
    if any(type(v) not in (float, int) or not -1 <= v <= 1 for v in pulse):
        raise ValueError("Reference excitation values must be finite and between -1 and 1.")
    mean = sum(pulse) / EXCITATION_SIZE
    rms = math.sqrt(sum(v*v for v in pulse) / EXCITATION_SIZE)
    if abs(mean) > .03 or not .035 <= rms <= .50 or max(abs(v) for v in pulse) < .30:
        raise ValueError("Reference excitation must be a nonflat, bounded periodic pulse with near-zero DC.")
    return tuple(float(v) for v in pulse)


def validated_document(document):
    """A portable profile contains numeric controls and optionally one pulse."""
    if not isinstance(document, dict):
        raise ValueError("Not a MOCHI voice profile.")
    fmt = document.get("format")
    if fmt == PROFILE_FORMAT:
        if set(document) != {"format", "settings", "excitation"}:
            raise ValueError("Not a MOCHI voice profile.")
        validated_excitation(document["excitation"])
    elif fmt == LEGACY_PROFILE_FORMAT:
        if set(document) != {"format", "settings"}:
            raise ValueError("Not a MOCHI voice profile.")
    else:
        raise ValueError("Not a MOCHI voice profile.")
    values = document["settings"]
    specs = ui_spec()["controls"]
    expected = {spec["key"] for spec in specs}
    if fmt == LEGACY_PROFILE_FORMAT:
        expected.difference_update(LEGACY_NEW_CONTROLS)
    if not isinstance(values, dict) or set(values) != expected:
        raise ValueError("Voice profile must contain all and only the acoustic settings.")
    values = dict(values)
    if fmt == LEGACY_PROFILE_FORMAT:
        for key in LEGACY_NEW_CONTROLS:
            values[key] = getattr(DEFAULT, key)
    for spec in specs:
        key = spec["key"]
        value = values[key]
        low, high, step = spec["min"], spec["max"], spec["step"]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"Invalid voice setting: {key}.")
        index = (value - low) / step
        if abs(index - round(index)) > 1e-6:
            raise ValueError(f"Voice setting is off its slider step: {key}.")
    return values


def profile_document(*, pitch=DEFAULT_PITCH, rate=DEFAULT_RATE, profile=None, excitation=None):
    """Construct a local JSON preset without recorded words, pitch or duration."""
    identity = validated_profile(profile)
    pulse = validated_excitation(excitation)
    settings = {"pitch": pitch, "rate": rate,
                **{key: getattr(identity, key) for key, *_ in CONTROLS}}
    document = {"format": PROFILE_FORMAT, "settings": settings,
                "excitation": list(pulse) if pulse is not None else None}
    validated_document(document)
    return document


def resonances(target, profile):
    """Frequency-dependent tract length and vowel colour, independent of F0.

    Front-vowel contrasts use less scaling of F2 than back vowels. Resonance
    colour shapes the upper formants differently from F1; this retains useful
    vowel distinctions rather than blindly pitch-shifting the complete wave.
    """
    f1, f2, f3 = target
    feminine = profile.feminine_resonance
    depth = profile.voice_depth
    f2_depth = 1 + (depth - 1) * (.78 if f2 > 1600 else 1.0)
    return (
        f1 * (1 + .10 * feminine) * (1 + .65 * (depth - 1)),
        f2 * (1 + .16 * feminine) * f2_depth,
        f3 * (1 + .19 * feminine) * depth,
        3500 * (1 + .13 * feminine) * (1 + .80 * (depth - 1)),
    )


class Biquad:
    """A fixed stable filter using normalized cookbook coefficients."""
    def __init__(self, b0, b1, b2, a0, a1, a2):
        self.b0, self.b1, self.b2 = b0/a0, b1/a0, b2/a0
        self.a1, self.a2 = a1/a0, a2/a0
        self.x1 = self.x2 = self.y1 = self.y2 = 0.

    def step(self, x):
        y = self.b0*x + self.b1*self.x1 + self.b2*self.x2 - self.a1*self.y1 - self.a2*self.y2
        self.x2, self.x1, self.y2, self.y1 = self.x1, x, self.y1, y
        return y


def warmth_filter(profile, sample_rate):
    """A gentle ~+2 dB peaking filter at 275 Hz at the default weight."""
    gain_db = 3.0 * profile.vocal_weight
    a = 10 ** (gain_db / 40)
    w = math.tau * 275 / sample_rate
    alpha = math.sin(w) / (2 * .85)
    c = math.cos(w)
    return Biquad(1+alpha*a, -2*c, 1-alpha*a, 1+alpha/a, -2*c, 1-alpha/a)


def brightness_filter(profile, sample_rate):
    """A gentle high shelf centered at 8.4 kHz (not a global low-pass)."""
    gain_db = -5.0 * (1 - profile.brightness)
    a = 10 ** (gain_db / 40)
    w = math.tau * 8400 / sample_rate
    c, s = math.cos(w), math.sin(w)
    # Shelf slope = 1, alpha as in the standard biquad equations.
    alpha = s / math.sqrt(2)
    beta = 2 * math.sqrt(a) * alpha
    return Biquad(
        a*((a+1)+(a-1)*c+beta), -2*a*((a-1)+(a+1)*c), a*((a+1)+(a-1)*c-beta),
        (a+1)-(a-1)*c+beta, 2*((a-1)-(a+1)*c), (a+1)-(a-1)*c-beta,
    )


def apply_timbre(samples, profile, sample_rate):
    warmth = warmth_filter(profile, sample_rate)
    brightness = brightness_filter(profile, sample_rate)
    for i, sample in enumerate(samples):
        samples[i] = brightness.step(warmth.step(sample))
