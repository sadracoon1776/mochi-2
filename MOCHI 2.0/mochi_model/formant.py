"""MOCHI's original, CPU-only, source-filter English speech synthesizer.

No speech API, voice model, recorded sounds, subprocess, or external dependencies.
CMUdict supplies pronunciations; the vocal tract and timing are implemented here.
"""
from __future__ import annotations

import hashlib
import io
import lzma
import math
import random
import re
import sys
import unicodedata
import wave
from array import array
from functools import lru_cache
from pathlib import Path

from . import voice_identity as identity
from .speech_text import normalize_measurements, plain_speech

SAMPLE_RATE = 22050
MAX_TEXT = 400
MAX_SECONDS = 45
DEFAULT_PITCH, DEFAULT_RATE = identity.DEFAULT_PITCH, identity.DEFAULT_RATE
PITCH_MIN, PITCH_MAX = identity.PITCH_MIN, identity.PITCH_MAX
RATE_MIN, RATE_MAX = identity.RATE_MIN, identity.RATE_MAX
DATA = Path(__file__).parent / "pronunciation"
COMPRESSED_SIZE = 752524
COMPRESSED_SHA256 = "f25ffc994713d828c255e2aa156795c63a992b99de28e4e8d289db89c3302028"
TEXT_SIZE = 3618488
TEXT_SHA256 = "81917843c7f44ce2b094ac63873c2c7a4cf802040792c455ba3ca406891c3d22"
DEMO = "Hello! I'm Mochi. This is my own voice. What shall we learn today?"
PAUSE_SECONDS = {" ": .018, ",": .15, ";": .20, ":": .18, ".": .24,
                 "!": .24, "?": .24, "?!": .28, "...": .43}
PHRASE_ENDS = frozenset(PAUSE_SECONDS) - {" "}

# Approximate adult vocal-tract resonances (Hz), manually chosen for a warm,
# deliberately synthetic voice. Two targets give diphthongs their movement.
VOWELS = {
    "AA": (730, 1090, 2440), "AE": (690, 1720, 2480),
    "AH": (570, 1190, 2390), "AO": (500, 850, 2440),
    "EH": (530, 1840, 2480), "ER": (480, 1360, 1690),
    "IH": (390, 1990, 2570), "IY": (290, 2280, 2990),
    "UH": (410, 1040, 2240), "UW": (300, 870, 2240),
}
DIPHTHONGS = {
    "AW": ("AA", "UW"), "AY": ("AA", "IY"),
    "EY": ("EH", "IY"), "OW": ("AO", "UW"), "OY": ("AO", "IY"),
}
SONORANTS = {
    "M": (250, 1050, 2200), "N": (300, 1700, 2600),
    "NG": (280, 2000, 2800), "L": (400, 1250, 2700),
    "R": (350, 1300, 1650), "W": (290, 750, 2200),
    "Y": (280, 2250, 2950),
}
# Noise resonances, bandwidths and power; voiced pairs retain a low buzz.
FRICATIVES = {
    "F": (1600, 3300, 6200, .30, False),
    "V": (1600, 3300, 6200, .23, True),
    "TH": (1900, 4200, 5800, .29, False),
    "DH": (1900, 4200, 5800, .22, True),
    "S": (2500, 4900, 6800, .60, False),
    "Z": (2500, 4900, 6800, .48, True),
    "SH": (1600, 2700, 4100, .52, False),
    "ZH": (1600, 2700, 4100, .43, True),
    "HH": (700, 1500, 2800, .25, False),
}
STOPS = {
    "P": (900, 1800, 3400, .32, False),
    "B": (900, 1800, 3400, .25, True),
    "T": (2100, 4200, 6500, .54, False),
    "D": (2100, 4200, 6500, .38, True),
    "K": (1200, 2300, 3800, .50, False),
    "G": (1200, 2300, 3800, .36, True),
}
LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "EY1", "B IY1", "S IY1", "D IY1", "IY1", "EH1 F", "JH IY1", "EY1 CH",
    "AY1", "JH EY1", "K EY1", "EH1 L", "EH1 M", "EH1 N", "OW1", "P IY1",
    "K Y UW1", "AA1 R", "EH1 S", "T IY1", "Y UW1", "V IY1", "D AH1 B AH0 L Y UW0",
    "EH1 K S", "W AY1", "Z IY1",
)))
# Project-specific pronunciation, independent of the upstream dictionary.
OVERRIDES = {
    "mochi": "M OW1 CH IY0", "ollama": "OW0 L AA1 M AH0",
    "vosk": "V AO1 S K", "llm": "EH1 L EH1 L EH1 M",
    "ai": "EY1 AY1", "api": "EY1 P IY1 AY1", "cpu": "S IY1 P IY1 Y UW1",
    "gpu": "JH IY1 P IY1 Y UW1", "html": "EY1 CH T IY1 EH1 M EH1 L",
    "ml": "EH1 M EH1 L", "kg": "K IH1 L AH0 G R AE2 M Z",
}
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def _verified_pronunciation_bytes():
    parts = [DATA / f"cmudict-{index:02d}.xzpart" for index in range(2)]
    if not all(path.is_file() and 0 < path.stat().st_size <= 400000 for path in parts):
        raise ValueError("MOCHI's pronunciation data is missing or incomplete.")
    compressed = b"".join(path.read_bytes() for path in parts)
    if len(compressed) != COMPRESSED_SIZE or hashlib.sha256(compressed).hexdigest() != COMPRESSED_SHA256:
        raise ValueError("MOCHI's pronunciation data failed its integrity check.")
    decoder = lzma.LZMADecompressor(memlimit=32 * 1024 * 1024)
    raw = decoder.decompress(compressed, max_length=TEXT_SIZE + 1)
    if not decoder.eof or decoder.unused_data or len(raw) != TEXT_SIZE or hashlib.sha256(raw).hexdigest() != TEXT_SHA256:
        raise ValueError("MOCHI's pronunciation data failed its integrity check.")
    return raw


@lru_cache(maxsize=1)
def lexicon():
    entries = {}
    raw=_verified_pronunciation_bytes()
    for line in raw.decode("utf-8").splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) > 1 and not fields[0].endswith(")"):
            entries.setdefault(fields[0], tuple(sys.intern(phone) for phone in fields[1:]))
    if len(entries) < 100000:
        raise ValueError("MOCHI's pronunciation dictionary is incomplete.")
    # The two representations are alternatives, not additive resident stores.
    _pronunciation_index.cache_clear()
    return entries


# Compact demand-scoped lookup for language checks: index dictionary offsets
# rather than expand 126,000 Python objects. No user-specific keys or cached
# dialogue are retained. The same integrity-checked offline asset is reused.
from threading import RLock

_PRONUNCIATION_LOCK=RLock()


@lru_cache(maxsize=1)
def _pronunciation_index():
    raw=_verified_pronunciation_bytes()
    offsets=[]
    pos=0
    for line in io.BytesIO(raw):
        fields=line.split(None,1)
        if len(fields)>1 and not fields[0].endswith(b")"):
            offsets.append(pos)
        pos+=len(line)
    if len(offsets)<100000:
        raise ValueError("MOCHI pronunciation index is incomplete.")
    def key(offset):
        end=raw.find(b" ",offset)
        if end<0:
            raise ValueError("Malformed pronunciation entry.")
        return raw[offset:end]
    # The verified CMU edition is almost, but not completely, sorted.
    # Stable offset sorting keeps the earliest canonical duplicate.
    offsets.sort(key=key)
    return raw,array("I",offsets)


def pronunciation_subset(words):
    """Read exact first dictionary pronunciations from a compact offset index.

    Reuse the expanded lexicon if the original voice path already has it;
    otherwise keep only verified public dictionary bytes and sorted offsets.
    No source writes, unknown words, or per-user cache keys are retained.
    """
    if not isinstance(words,(tuple,list,set,frozenset)) or len(words)>512:
        raise ValueError("Pronunciation lookup needs at most 512 words.")
    if any(not isinstance(w,str) or not re.fullmatch(r"[a-z]+(?:'[a-z]+)?",w) or len(w)>80 for w in words):
        raise ValueError("Unsupported pronunciation word.")
    words=set(words)
    if not words:
        return {}
    with _PRONUNCIATION_LOCK:
        if lexicon.cache_info().currsize:
            # Do not retain both representations once the full speech lexicon exists.
            _pronunciation_index.cache_clear()
            known=lexicon()
            return {w:known[w] for w in words if w in known}
        raw,offsets=_pronunciation_index()
    result={}
    for word in words:
        target=word.encode("ascii")
        lo,hi=0,len(offsets)
        while lo<hi:
            mid=(lo+hi)//2
            pos=offsets[mid]
            end=raw.find(b" ",pos)
            if raw[pos:end]<target:
                lo=mid+1
            else:
                hi=mid
        if lo<len(offsets):
            pos=offsets[lo];end=raw.find(b" ",pos)
            if raw[pos:end]==target:
                endline=raw.find(b"\n",end)
                if endline<0:endline=len(raw)
                result[word]=tuple(sys.intern(phone) for phone in raw[end+1:endline].split(b"#",1)[0].decode("utf-8").split())
    return result


def pronunciation_variants_subset(words):
    """Demand-scoped alternatives from the same verified CMU edition.

    Alternate entries immediately follow their canonical spelling in this
    pinned asset. No private keys/corpus or alternate permanent index is kept.
    When the expanded speech lexicon is live, scan an ephemeral verified
    byte copy instead of retaining the compact index alongside it.
    """
    if (not isinstance(words, (tuple, list, set, frozenset)) or len(words)>512
            or any(not isinstance(w,str) or not re.fullmatch(r"[a-z]+(?:'[a-z]+)?",w)
                   or len(w)>80 for w in words)):
        raise ValueError("Unsupported pronunciation word set.")
    targets={word.encode("ascii"):word for word in words}
    if not targets:
        return {}
    with _PRONUNCIATION_LOCK:
        if lexicon.cache_info().currsize:
            raw=_verified_pronunciation_bytes()
            positions=None
        else:
            raw,positions=_pronunciation_index()
    found={}
    def collect(line):
        fields=line.split(b"#",1)[0].split()
        if len(fields)<2:
            return
        key=fields[0].split(b"(",1)[0]
        if key in targets:
            found.setdefault(targets[key],[]).append(tuple(p.decode("ascii") for p in fields[1:]))
    if positions is None:
        for line in io.BytesIO(raw):
            collect(line)
    else:
        for target in targets:
            lo,hi=0,len(positions)
            while lo<hi:
                mid=(lo+hi)//2
                off=positions[mid]
                if raw[off:raw.find(b" ",off)]<target:
                    lo=mid+1
                else:
                    hi=mid
            if lo>=len(positions):continue
            off=positions[lo]
            if raw[off:raw.find(b" ",off)]!=target:continue
            while off<len(raw):
                end=raw.find(b"\n",off)
                if end<0:end=len(raw)
                row=raw[off:end]
                key=row.split(b" ",1)[0]
                if key!=target and not re.fullmatch(re.escape(target)+rb"\(\d+\)",key):
                    break
                collect(row)
                off=end+1
    return {word:tuple(dict.fromkeys(phones)) for word,phones in found.items()}


def integer_words(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10 - 2] + (" " + ONES[n % 10] if n % 10 else "")
    for scale, word in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= scale:
            return integer_words(n // scale) + " " + word + (" " + integer_words(n % scale) if n % scale else "")
    raise AssertionError(n)


def number_words(raw):
    raw = raw.replace(",", "")
    whole, dot, decimal = raw.partition(".")
    if len(whole) > 12 or (len(whole) > 1 and whole.startswith("0")):
        spoken = " ".join(ONES[int(d)] for d in whole)
    else:
        spoken = integer_words(int(whole))
    return spoken + (" point " + " ".join(ONES[int(d)] for d in decimal) if dot else "")


def normalize(text):
    # Strip formatting/URLs, not the actual reply. These are speech-only edits.
    text = normalize_measurements(plain_speech(text))
    text = unicodedata.normalize("NFKD", text.replace("’", "'").replace("‘", "'"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[*#`_]", "", text)
    text = text.translate(str.maketrans({"–": ", ", "—": ", ", "…": "...", "°": " degrees ",
                                         "%": " percent ", "&": " and ", "+": " plus ", "=": " equals "}))
    text = re.sub(r"(?<!\w)-(?=\d)", " minus ", text)
    text = re.sub(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?",
                  lambda m: " " + number_words(m.group()) + " ", text)
    return text


# A compact, deterministic fallback for names/novel English words. Unknown
# letter combinations are approximated, not presented as verified pronunciation.
GRAPHEMES = (
    ("tion", "SH AH0 N"), ("sion", "ZH AH0 N"), ("tch", "CH"), ("dge", "JH"),
    ("igh", "AY1"), ("eigh", "EY1"), ("ough", "OW1"), ("ph", "F"),
    ("sh", "SH"), ("ch", "CH"), ("th", "TH"), ("ng", "NG"), ("ck", "K"),
    ("qu", "K W"), ("wh", "W"), ("ee", "IY1"), ("ea", "IY1"),
    ("oo", "UW1"), ("ai", "EY1"), ("ay", "EY1"), ("oa", "OW1"),
    ("ow", "AW1"), ("ou", "AW1"), ("oi", "OY1"), ("oy", "OY1"),
    ("er", "ER1"), ("ir", "ER1"), ("ur", "ER1"), ("ar", "AA1 R"), ("or", "AO1 R"),
)
SINGLE = dict(zip("abcdefghijklmnopqrstuvwxyz",
    "AE1 B K D EH1 F G HH IH1 JH K L M N AA1 P K R S T AH1 V W K Y Z".split()))


def pronounce(word):
    lower = word.lower()
    if lower in OVERRIDES:
        return tuple(OVERRIDES[lower].split())
    entries = lexicon()
    if lower in entries:
        return entries[lower]
    clean = re.sub(r"[^a-z]", "", lower)
    if not clean:
        return ()
    if (word.isupper() and len(word) <= 12) or not re.search("[aeiouy]", clean):
        return tuple(phone for letter in clean for phone in LETTERS[letter].split())
    result = []
    i = 0
    while i < len(clean):
        if i == len(clean) - 1 and clean[i] == "e" and len(clean) > 3:
            break
        for grapheme, phones in GRAPHEMES:
            if clean.startswith(grapheme, i):
                result.extend(phones.split())
                i += len(grapheme)
                break
        else:
            char = clean[i]
            if char in "cg" and clean[i + 1:i + 2] in ("e", "i", "y"):
                result.append("S" if char == "c" else "JH")
            elif char == "x":
                result.extend(("K", "S"))
            else:
                result.append(SINGLE[char])
            i += 1
    # Stress the first vowel, reduce the rest in unknown words.
    stressed = False
    for i, phone in enumerate(result):
        if phone.endswith("1"):
            if stressed:
                result[i] = phone[:-1] + "0"
            stressed = True
    return tuple(result)


def phonetic_text(text):
    """List (phone, stress) pairs plus pauses and sentence intonation markers."""
    result = []
    for token in re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?|\.{3,}|[!?]+|[.,;:\n]", normalize(text)):
        if token[0] in ".!?,;:\n":
            if token.startswith("."):
                marker = "..." if len(token) >= 3 else "."
            elif token[0] in "!?":
                marker = "?!" if "?" in token and "!" in token else token[0]
            else:
                marker = "," if token == "\n" else token
            if result and result[-1][0] == " ":
                result.pop()
            if result and result[-1][0] not in PHRASE_ENDS:
                result.append((marker, 0))
        else:
            for phone in pronounce(token):
                result.append((phone.rstrip("012"), int(phone[-1]) if phone[-1].isdigit() else 0))
            result.append((" ", 0))
    if result and result[-1][0] == " ":
        result[-1] = (".", 0)
    return result


def _vocal_target(phone):
    if phone in VOWELS:
        return VOWELS[phone]
    if phone in DIPHTHONGS:
        return VOWELS[DIPHTHONGS[phone][0]]
    return SONORANTS.get(phone)


def _mix(a, b, amount):
    return tuple(x + (y - x) * amount for x, y in zip(a, b))


class Resonator:
    """One stable second-order band-pass resonator, continuously retunable."""
    def __init__(self):
        self.y1 = self.y2 = 0.0
        self.coeff(1000, 100)

    def coeff(self, hz, bandwidth):
        omega = math.tau * hz / SAMPLE_RATE
        radius = math.exp(-math.pi * bandwidth / SAMPLE_RATE)
        self.a = 2 * radius * math.cos(omega)
        self.b = -(radius * radius)
        self.g = (1 - radius) * 2 * math.sin(omega)

    def step(self, sample):
        y = self.g * sample + self.a * self.y1 + self.b * self.y2
        self.y2, self.y1 = self.y1, y
        return y


class Voice:
    def __init__(self, pitch, rate, profile=identity.DEFAULT, excitation=None):
        self.pitch, self.rate, self.profile = pitch, rate, profile
        self.excitation = identity.validated_excitation(excitation)
        self.lilt = min(1., profile.syllable_lilt / .5)
        # More weight -> shorter glottal open phase, stronger upper harmonics.
        self.pulse_width = .080 - .038 * profile.vocal_weight
        self.pulse_mean = self.pulse_width * 2 / math.pi
        self.pulse_gain = .275 / self.pulse_width
        self.phrase_samples = 0
        self.glottal_cycle = 0
        self.breath_rng = random.Random(71)
        self.texture_rng = random.Random(83)
        self.period_scale = 1.
        self.cycle_amplitude = 1.
        self.phase = 0.0
        self.smoothed_pitch = None
        self.pitch_alpha = 1 - math.exp(-1 / (SAMPLE_RATE * (.022 - .010 * self.lilt)))
        self.voiced = [Resonator() for _ in range(4)]
        # Optional parallel upper-formant reinforcement, separate from the
        # tract length and post-filter brightness controls. Zero is identical
        # to the original warm base voice.
        self.presence = [Resonator() for _ in range(3)] if profile.upper_formant_presence else []
        self.previous_source = 0.
        self.noisy = [Resonator() for _ in range(3)]
        self.rng = random.Random(27)  # repeatable voice; no external samples
        self.samples = array("f")
        self.previous = None
        self.prevphone = ""

    def emit(self, duration, start, end, *, volume=1.0, noise=None,
             pitch_start=1.0, pitch_end=1.0, inflection=0., bandwidth=(85, 115, 180, 250)):
        n = min(round(duration * SAMPLE_RATE / self.rate), MAX_SECONDS * SAMPLE_RATE - len(self.samples))
        if n <= 0:
            return
        if start is None and noise is None:
            self.samples.extend(array("f", [0]) * n)
            self.previous = None
            self.phrase_samples += n
            # Clear resonance tails through a closure; no old vowel carries into a word.
            self.previous_source = 0.
            for r in self.voiced + self.noisy + self.presence:
                r.y1 = r.y2 = 0
            return
        if start is not None:
            last = self.previous or start
            end = end or start
        else:
            last = None
        if noise:
            freqs, power = noise
            for r, f, bw in zip(self.noisy, freqs, (900, 1300, 1600)):
                r.coeff(f, bw)
        out = self.samples
        # Continuous oscillator; update formant coefficients once per 4 ms frame.
        fade = max(1, min(n // 4, int(SAMPLE_RATE * .009)))
        vocal_gain = 0.0
        # Hoist segment-invariant operations out of the 22 kHz sample loop.
        # The exact oscillator/filter arithmetic and RNG sequence are unchanged.
        denominator = max(1, n - 1)
        profile = self.profile
        append = out.append
        breath_sample = self.breath_rng.uniform
        sin = math.sin
        pi = math.pi
        voiced_steps = tuple(resonator.step for resonator in self.voiced)
        noisy_steps = tuple(resonator.step for resonator in self.noisy)
        presence_steps = tuple(resonator.step for resonator in self.presence)
        for i in range(n):
            frac = i / denominator
            if start is not None and i % 88 == 0:
                target = _mix(start, end, max(0., (frac - .22) / .78))
                if i < 440:
                    target = _mix(last, target, i / 440)
                # A cascade of vocal-tract resonators preserves the relative
                # formant peaks. Equalize overall level for close vowels.
                vocal_gain = .045 * (700 / target[0]) ** 1.5
                formants = identity.resonances(target, self.profile)
                for r, f, bw in zip(self.voiced, formants, bandwidth):
                    r.coeff(f, bw)
                    r.g = 1 - r.a - r.b
                if self.presence:
                    for r, f, bw in zip(self.presence, formants[1:], (150, 230, 330)):
                        r.coeff(f, bw)
            value = 0.0
            if start is not None:
                requested_pitch = self.pitch * (pitch_start + (pitch_end - pitch_start) * frac)
                if inflection:
                    requested_pitch *= 1 + inflection * sin(pi * frac) - .15 * inflection * frac
                if self.smoothed_pitch is None:
                    self.smoothed_pitch = requested_pitch
                else:
                    self.smoothed_pitch += self.pitch_alpha * (requested_pitch - self.smoothed_pitch)
                frequency = self.smoothed_pitch
                # Restrained irregular pulses only at the onset of genuinely
                # low-register phrases. No continuous sung vibrato.
                fry = profile.glottal_fry if frequency < 165 and self.phrase_samples + i < .11 * SAMPLE_RATE else 0.
                if fry:
                    frequency *= 1 - .10 * fry * (1 if self.glottal_cycle % 2 else -.5)
                # Optional tiny inter-cycle perturbations, not a global pitch
                # shift. Percentages are control amplitudes; they are not
                # guaranteed to equal clinical jitter/shimmer measurements.
                phase = self.phase + frequency / (self.period_scale * SAMPLE_RATE)
                if phase >= 1:
                    self.glottal_cycle += 1
                    phase -= 1
                    if profile.jitter_percent:
                        self.period_scale = 1 + self.texture_rng.uniform(-1.5, 1.5) * profile.jitter_percent / 100
                    if profile.shimmer_percent:
                        self.cycle_amplitude = 1 + self.texture_rng.uniform(-1.5, 1.5) * profile.shimmer_percent / 100
                self.phase = phase
                # A short glottal pulse excites a harmonic spectrum; resonators
                # shape this into vowels rather than playing pitched sine tones.
                pulse = sin(pi * phase / self.pulse_width) if phase < self.pulse_width else 0.0
                source = (pulse - self.pulse_mean) * self.pulse_gain
                if self.excitation is not None:
                    # Interpolate an aggregate, pitch-normalized glottal pulse.
                    # No frames of the original vocal tract or note sequence.
                    address = phase * len(self.excitation)
                    j = int(address)
                    fraction = address - j
                    template = 4.7 * (self.excitation[j % len(self.excitation)] * (1 - fraction) +
                                      self.excitation[(j + 1) % len(self.excitation)] * fraction)
                    # Vocal weight still modifies excitation and low-mid EQ.
                    blend = min(.25, abs(self.profile.vocal_weight - .7) * .6)
                    source = template * (1 - blend) + source * blend
                if profile.shimmer_percent:
                    source *= self.cycle_amplitude
                if fry and self.glottal_cycle % 2:
                    source *= 1 - .12 * fry
                # Separate aspiration source: changing breathiness never changes
                # the random sequence used for unvoiced consonants.
                source += breath_sample(-1., 1.) * .55 * profile.breathiness
                value = volume * vocal_gain * voiced_steps[3](voiced_steps[2](voiced_steps[1](voiced_steps[0](source))))
                if self.presence:
                    # A differentiated glottal source emphasizes higher
                    # harmonics without changing F0 or copying a recorded voice.
                    edge = source - self.previous_source
                    self.previous_source = source
                    value += volume * profile.upper_formant_presence * (
                        .78 * presence_steps[0](edge) + .60 * presence_steps[1](edge) + .25 * presence_steps[2](edge))
            if noise:
                source = self.rng.uniform(-1.0, 1.0)
                value += power * (noisy_steps[0](source) * .35 + noisy_steps[1](source) * .7 + noisy_steps[2](source) * .65)
            # Fade intervals never overlap: fade <= n/4 (except the final
            # one/two-sample bound, where at least one end is exactly zero).
            if i < fade:
                envelope = i / fade
            elif n - 1 - i < fade:
                envelope = (n - 1 - i) / fade
            else:
                envelope = 1.0
            append(value * envelope)
        # Mild per-segment level compensation: preserve relative emphasis and
        # keep closed vowels and consonant edges audible in the darker profile.
        segment = out[-n:]
        rms = math.sqrt(sum(v*v for v in segment) / n)
        desired = .165 * volume if start is not None else (.105 if noise else 0.)
        if start is not None and noise:
            desired = max(desired, .085)
        correction = min(2.4, max(.5, desired / max(rms, .0001)))
        scale = .5 + .5 * correction
        for j in range(len(out)-n, len(out)):
            out[j] *= scale
        self.phrase_samples += n
        self.previous = end if start is not None else None

    def phone(self, p, stress, next_phone, contour, end_contour):
        previous = self.prevphone
        self.prevphone = p
        if p in PAUSE_SECONDS:
            duration = PAUSE_SECONDS[p]
            if p != " ":
                duration *= .9 + .28 * self.profile.emotional_intensity
            self.emit(duration, None, None)
            if p != " ":
                self.phrase_samples = 0
                self.glottal_cycle = 0
                self.smoothed_pitch = None
                self.period_scale = self.cycle_amplitude = 1.
            return
        pitch_args = dict(pitch_start=contour, pitch_end=end_contour)
        if p in VOWELS or p in DIPHTHONGS:
            if previous in STOPS:
                locus = {"P": 800, "B": 800, "T": 1800, "D": 1800, "K": 2200, "G": 2200}
                self.previous = (300, locus[previous], 2500)
            duration = (.126 if stress == 1 else .105 if stress == 2 else .078)
            # Emotion alters emphasis/timing on this same voice, not its identity.
            if stress:
                duration *= .96 + .14 * self.profile.emotional_intensity
            energy = (.91 + .25 * self.profile.emotional_intensity) if stress else .84
            pitch_args["inflection"] = .45 * self.profile.syllable_lilt * (
                1.0 if stress == 1 else .55 if stress == 2 else .25)
            if p in DIPHTHONGS:
                a, b = DIPHTHONGS[p]
                self.emit(duration * 1.35, VOWELS[a], VOWELS[b], volume=energy, **pitch_args)
            else:
                target = VOWELS[p]
                if p == "AH" and not stress:
                    target = (480, 1450, 2450)
                following = _vocal_target(next_phone)
                coda = _mix(target, following, .22 * self.lilt) if following and self.lilt else target
                self.emit(duration, target, coda, volume=energy, **pitch_args)
        elif p in SONORANTS:
            target = SONORANTS[p]
            following = _vocal_target(next_phone) or target
            nasal = p in ("M", "N", "NG")
            self.emit(.062 if nasal else .070, target, _mix(target, following, .43),
                      volume=.50 if nasal else .74, **pitch_args)
        elif p in FRICATIVES:
            f1, f2, f3, level, voiced = FRICATIVES[p]
            target = (260, 1300, 2450) if voiced else None
            if p == "HH" and _vocal_target(next_phone):
                f1, f2, f3 = _vocal_target(next_phone)
            self.emit(.092 if p in ("S", "SH", "F", "TH") else .069, target, target,
                      volume=.28, noise=((f1, f2, f3), level), **pitch_args)
        elif p in STOPS:
            f1, f2, f3, level, voiced = STOPS[p]
            self.emit(.040, (200, 1000, 2300) if voiced else None, None, volume=.17, **pitch_args)
            self.emit(.023 if voiced else .038, None, None, noise=((f1, f2, f3), level))
        elif p in ("CH", "JH"):
            self.phone("T" if p == "CH" else "D", 0, next_phone, contour, end_contour)
            self.phone("SH" if p == "CH" else "ZH", 0, next_phone, contour, end_contour)


def synthesize(text, *, pitch=DEFAULT_PITCH, rate=DEFAULT_RATE, profile=None, excitation=None):
    """Return bounded mono PCM WAV bytes. No files or memory records are written."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise ValueError(f"Speech needs 1 to {MAX_TEXT} characters per request.")
    if (type(pitch) not in (int, float) or not PITCH_MIN <= pitch <= PITCH_MAX or
            type(rate) not in (int, float) or not RATE_MIN <= rate <= RATE_MAX):
        raise ValueError("Pitch must be 100–360 Hz and speed 0.75–1.30.")
    settings = identity.validated_profile(profile)
    sequence = phonetic_text(text)
    if not sequence or not any(p not in PAUSE_SECONDS for p, _ in sequence):
        raise ValueError("No speakable English text was found.")
    voice = Voice(float(pitch), float(rate), settings, excitation)
    # Split phrases at punctuation so questions rise and statements resolve.
    start = 0
    while start < len(sequence):
        end = start
        while end < len(sequence) and sequence[end][0] not in PHRASE_ENDS:
            end += 1
        terminal = sequence[end][0] if end < len(sequence) else "."
        count = max(1, end - start)
        for i in range(start, min(end + 1, len(sequence))):
            p, stress = sequence[i]
            progress = (i - start) / count
            next_phone = sequence[i + 1][0] if i + 1 < len(sequence) else ""
            base = (1.03 + .025 * voice.lilt) - (.10 + .05 * voice.lilt) * progress
            if terminal in {"?", "?!"}:
                base += (.22 + .11 * voice.lilt) * max(0., (progress - .60) / .40)
                if terminal == "?!":
                    base += .045 + .03 * voice.lilt
            elif terminal == "!":
                base += .08 + .06 * voice.lilt
            elif terminal == "...":
                # A thoughtful trailing phrase resolves more gently before
                # the natural longer pause; no change to the voice identity.
                base += .04 * progress
            emphasis = (.075 if stress == 1 else .025 if stress == 2 else 0.) * (.7 + .85 * settings.emotional_intensity)
            expression = .35 + 1.2 * settings.pitch_expression
            contour = 1 + (base - 1 + emphasis) * expression
            end_contour = 1 + (base - 1 + emphasis * .45) * expression
            voice.phone(p, stress, next_phone, contour, end_contour)
        start = end + 1
        if len(voice.samples) >= MAX_SECONDS * SAMPLE_RATE:
            raise ValueError("Speech is too long; split it into shorter phrases.")
    identity.apply_timbre(voice.samples, settings, SAMPLE_RATE)
    peak = max(abs(v) for v in voice.samples)
    gain = min(3.2, .86 / max(peak, .001))
    pcm = array("h", (int(max(-1., min(1., x * gain)) * 32767) for x in voice.samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())
    return output.getvalue()


def main():
    """Render the same original voice to a user-selected WAV file offline."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output WAV file")
    parser.add_argument("--text", default=DEMO)
    parser.add_argument("--pitch", type=float)
    parser.add_argument("--rate", type=float)
    parser.add_argument("--profile-file", type=Path, help="Load a portable MOCHI voice profile")
    for key, label, low, high, _, _ in identity.CONTROLS:
        parser.add_argument("--" + key.replace("_", "-"), type=float,
                            help=f"{label} ({low} to {high}); default {getattr(identity.DEFAULT, key)}")
    args = parser.parse_args()
    import json
    profile, pulse = {}, None
    pitch, rate = DEFAULT_PITCH, DEFAULT_RATE
    if args.profile_file:
        if args.profile_file.stat().st_size > identity.PROFILE_LIMIT:
            parser.error("Voice profile file exceeds the size limit.")
        document = json.loads(args.profile_file.read_text(encoding="utf-8-sig"))
        profile = identity.validated_document(document)
        pitch, rate = profile.pop("pitch"), profile.pop("rate")
        pulse = document.get("excitation")
    profile.update({key: getattr(args, key) for key, *_ in identity.CONTROLS if getattr(args, key) is not None})
    args.output.write_bytes(synthesize(args.text, pitch=pitch if args.pitch is None else args.pitch,
                                      rate=rate if args.rate is None else args.rate, profile=profile,
                                      excitation=pulse))
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
