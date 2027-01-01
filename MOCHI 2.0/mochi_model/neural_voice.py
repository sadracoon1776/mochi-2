"""Optional offline Piper → OpenVoice V2 speech, using MOCHI's supplied samples.

No optional package, model, voice sample or network is touched on import.
Installation is an explicit owner operation. Speech uses only verified local
model files, the vendored MIT OpenVoice converter, and the two named MP4s.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = ROOT / "MOCHI 2.0"
SAMPLE_NAMES = ("MOCHI Voice Sample 1.mp4", "MOCHI Voice Sample 2.mp4")
MAX_TEXT = 180
SAMPLE_RATE = 22050
MAX_SECONDS = 30
MAX_REFERENCE_BYTES = 25_000_000
PIPER_VERSION = "1.9.3"
FFMPEG_VERSION = "0.8.2"
CLEAR_VOICE_NAME = "MOCHI Refined Clear Voice"
CLEAR_VOICE_VERSION = "1.0"
CLEAR_VOICE_RATE = .95
CLEAR_VOICE_PREVIEW = "A, E, I, O, U. Beat, bit, bet, bat, but, boot, book. Hello, I'm Mochi."
CLEAR_VOICE_PRACTICE = ("I beat the drum. Take a little bit. I bet you can. A bat flew past. But wait. My boot is wet. Read a book.")
DEFAULT_STRENGTH = .65
DEFAULT_CONVERSION_NOISE = .10
OPENVOICE_REVISION = "fd981100305a0e4291f93a9ad169c6d9f7bed54a"
PIPER_REVISION = "b35e8d70c72a6e090b48d2886a80bce91d8a9593"
OV_URL = f"https://huggingface.co/myshell-ai/OpenVoiceV2/resolve/{OPENVOICE_REVISION}/converter"
PIPER_URL = f"https://huggingface.co/rhasspy/piper-voices/resolve/{PIPER_REVISION}/en/en_US/amy/medium"
# Separate, optional Italian voice from the same immutable official revision.
# LFS SHA/size verified from HF tree metadata; config/card hashed directly.
# The official Paola card identifies the Italian CC0 dataset and 22,050 Hz.
PIPER_IT_URL = f"https://huggingface.co/rhasspy/piper-voices/resolve/{PIPER_REVISION}/it/it_IT/paola/medium"


@dataclass(frozen=True)
class Asset:
    file: str
    url: str
    size: int
    sha256: str


ASSETS = (
    Asset("converter.pth", OV_URL + "/checkpoint.pth", 131320490,
          "9652c27e92b6b2a91632590ac9962ef7ae2b712e5c5b7f4c34ec55ee2b37ab9e"),
    Asset("converter.json", OV_URL + "/config.json", 838,
          "9dfff60350b8c63f2c664efd92a61b2516efb22671466960f0e5dfebd881fa47"),
    Asset("en_US-amy-medium.onnx", PIPER_URL + "/en_US-amy-medium.onnx", 63221984,
          "cf9ccdec59f05adee47173f6fb4d89e8b0c5f30c178748d2572fe4efd1d2724c"),
    Asset("en_US-amy-medium.onnx.json", PIPER_URL + "/en_US-amy-medium.onnx.json", 6289,
          "27490c2197e3e7b566b051fc0b1dae21200e72b44c209731419effdbbe0789e5"),
    Asset("PIPER_MODEL_CARD", PIPER_URL + "/MODEL_CARD", 461,
          "01937275ee0231667fdfb8eec381948acdc9ace98d4bab625dd30dc55c0f3cfe"),
)
ITALIAN_ASSETS = (
    Asset("it_IT-paola-medium.onnx", PIPER_IT_URL + "/it_IT-paola-medium.onnx", 63221984,
          "f9b8658aa8c01f8280aa88488f6e7643a639b6225a81514c40440a01f6364a20"),
    Asset("it_IT-paola-medium.onnx.json", PIPER_IT_URL + "/it_IT-paola-medium.onnx.json", 6114,
          "10e46e8534dd2d4051f1534ba6542f189f854454acea44a6d45ff464a83260fa"),
    Asset("PIPER_IT_MODEL_CARD", PIPER_IT_URL + "/MODEL_CARD", 452,
          "5213acedfdf04bacd511b8635697741a753aac40b769e64d9c52a58b56f78950"),
)
PIPER_MODELS={"en":"en_US-amy-medium","it":"it_IT-paola-medium"}


def piper_assets(locale):
    if locale=="en":return ASSETS[2:]
    if locale=="it":return ITALIAN_ASSETS
    raise ValueError("This language has no supported local Piper voice.")


_SETUP_LOCK = threading.Lock()
_ENGINE_LOCK = threading.RLock()
_ENGINE = None
_ENGINE_KEY = None
_PIPER = None
_PIPER_KEY = None


def default_rate(engine: str) -> float:
    return CLEAR_VOICE_RATE if engine == "piper" else 1.


def clear_voice_identity() -> dict:
    """Owner-approved baseline; only rendering, not a claim of new training."""
    return {"name": CLEAR_VOICE_NAME, "version": CLEAR_VOICE_VERSION,
            "engine": "piper", "model": "en_US-amy-medium",
            "rate": CLEAR_VOICE_RATE, "sample_rate": SAMPLE_RATE,
            "sentence_silence": .10, "conversion": False,
            "preview": CLEAR_VOICE_PREVIEW, "practice": CLEAR_VOICE_PRACTICE}


def directory_for(data: Path) -> Path:
    """Keep optional model data in the existing backup-excluded voice folder."""
    return Path(data) / "voice" / "openvoice"


def sample_paths() -> tuple[Path, Path]:
    paths = []
    for name in SAMPLE_NAMES:
        # Prefer the owner's existing repository-level sample. Signed updater
        # copies missing defaults inside the app, never replacing owner audio.
        root_sample = ROOT / name
        path = root_sample if root_sample.exists() else APP_ROOT / name
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_REFERENCE_BYTES:
            raise ValueError("Both named MOCHI Voice Sample MP4s must be present beside the interface or inside the app.")
        paths.append(path)
    return tuple(paths)


def vendor_root() -> Path:
    # Signed updates place the approved runtime modules inside the app.
    for parent in (APP_ROOT, ROOT):
        root = parent / "OpenVoice-main"
        required = ("__init__.py", "models.py", "commons.py", "attentions.py", "modules.py", "transforms.py")
        if all((root / "openvoice" / name).is_file() for name in required):
            return root
    raise ValueError("The vendored OpenVoice-main source is missing. Update MOCHI first.")


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _size_ok(path, asset):
    return path.is_file() and path.stat().st_size == asset.size


def _verified(path: Path, asset: Asset) -> bool:
    return _size_ok(path, asset) and _digest(path) == asset.sha256


def verify_assets(directory: Path):
    for asset in ASSETS:
        if not _verified(directory / asset.file, asset):
            raise ValueError(f"OpenVoice asset missing or integrity check failed: {asset.file}. "
                             "Run MOCHI.bat --setup-openvoice online, or supply the verified local file.")


def _installed(package, version=None):
    try:
        installed = importlib.metadata.version(package)
        return version is None or installed == version
    except importlib.metadata.PackageNotFoundError:
        return False


def status(directory: Path) -> dict:
    """Cheap readiness check. No model import, download, hashing, or inference."""
    shared=[]
    if not _installed("piper-tts", PIPER_VERSION):
        shared.append(f"piper-tts {PIPER_VERSION}")
    if not all(importlib.util.find_spec(module) is not None for module in ("numpy", "onnxruntime")):
        shared.append("NumPy / ONNX Runtime")
    piper_missing = [asset.file for asset in piper_assets("en") if not _size_ok(directory / asset.file, asset)] + shared
    italian_missing = [asset.file for asset in piper_assets("it") if not _size_ok(directory / asset.file, asset)] + shared
    missing = [asset.file for asset in ASSETS[:2] if not _size_ok(directory / asset.file, asset)] + piper_missing
    if importlib.util.find_spec("torch") is None:
        missing.append("PyTorch")
    if shutil.which("ffmpeg") is None and not _installed("imageio-ffmpeg", FFMPEG_VERSION):
        missing.append("FFmpeg")
    try:
        sample_paths()
        vendor_root()
    except ValueError as error:
        missing.append(str(error))
    return {"engine": "openvoice", "ready": not missing, "missing": missing,
            "piper_ready": not piper_missing, "piper_missing": piper_missing,
            "piper_italian_ready": not italian_missing, "piper_italian_missing": italian_missing,
            "piper_locales":{"en":{"model":PIPER_MODELS["en"],"files_present":not piper_missing},
                             "it":{"model":PIPER_MODELS["it"],"files_present":not italian_missing}},
            "clear_identity": clear_voice_identity(),
            "message": ("OpenVoice is installed locally; the first preview loads the models."
                        if not missing else "OpenVoice is not set up. Close MOCHI and run MOCHI.bat --setup-openvoice once while online.")}


def _locked() -> bool:
    return os.environ.get("MOCHI_OFFLINE_LOCK", "").strip() == "1"


def _download(directory, asset):
    """Explicit setup only: stream a pinned asset, verify, atomically install."""
    if _locked():
        raise ValueError("Offline lock is active; model downloads are disabled.")
    target = directory / asset.file
    if _verified(target, asset):
        return
    from mochi.core import atomic_binary_write
    def before():
        return True if _verified(target, asset) else None
    def render(dest):
        digest = hashlib.sha256()
        length = 0
        print(f"Downloading {asset.file} ({asset.size // 1024:,} KiB)...", flush=True)
        with urllib.request.urlopen(asset.url, timeout=90) as response:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                length += len(block)
                if length > asset.size:
                    raise ValueError(f"Unexpected asset size for {asset.file}.")
                digest.update(block)
                dest.write(block)
        if length != asset.size or digest.hexdigest() != asset.sha256:
            raise ValueError(f"Downloaded {asset.file} failed its published/pinned integrity check.")
    atomic_binary_write(target, render, before=before)


def setup(directory: Path, *, piper_only: bool = False, locale="en") -> dict:
    """Owner-chosen, one-time online installation. Never called at normal startup."""
    if locale not in PIPER_MODELS or (locale!="en" and not piper_only):
        raise ValueError("Only a supported standalone Piper voice can be installed for this language.")
    with _SETUP_LOCK:
        if _locked():
            raise ValueError("Offline lock is active. First-time speech setup requires an explicit online launch.")
        if not piper_only:
            sample_paths()
            vendor_root()
        packages = []
        if not _installed("piper-tts", PIPER_VERSION):
            packages.append(f"piper-tts=={PIPER_VERSION}")
        if not piper_only and shutil.which("ffmpeg") is None and not _installed("imageio-ffmpeg", FFMPEG_VERSION):
            packages.append(f"imageio-ffmpeg=={FFMPEG_VERSION}")
        if packages:
            subprocess.run([sys.executable, "-m", "pip", "install", *packages], check=True, timeout=900)
        importlib.invalidate_caches()
        chosen=piper_assets(locale) if piper_only else ASSETS
        for asset in chosen:
            _download(directory, asset)
        if piper_only:
            for asset in chosen:
                if not _verified(directory / asset.file, asset):
                    raise ValueError(f"Piper asset missing or integrity check failed: {asset.file}")
            result = status(directory)
            ready_key="piper_italian_ready" if locale=="it" else "piper_ready"
            missing_key="piper_italian_missing" if locale=="it" else "piper_missing"
            if not result[ready_key]:
                raise ValueError("Piper setup is incomplete: " + "; ".join(result[missing_key]))
            print("Piper "+locale+" assets are ready for local use. Launch with MOCHI.bat --offline after setup.", flush=True)
            return result
        verify_assets(directory)
        result = status(directory)
        if not result["ready"]:
            raise ValueError("OpenVoice setup is incomplete: " + "; ".join(result["missing"]))
        print("OpenVoice is ready for local use. Launch with MOCHI.bat --offline after setup.", flush=True)
        return result


def _ffmpeg():
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    # imageio-ffmpeg ships a local binary; get_ffmpeg_exe does not fetch one.
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _decode_reference(path: Path):
    import numpy as np
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_REFERENCE_BYTES:
        raise ValueError("A MOCHI voice sample is missing or too large.")
    # Only a fixed local file; no remote media protocol, shell, or downloaded codec.
    completed = subprocess.run(
        [_ffmpeg(), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
         "-i", str(path), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-t", "30", "-f", "s16le", "pipe:1"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45,
    )
    if not 2 * SAMPLE_RATE <= len(completed.stdout) <= 2 * SAMPLE_RATE * MAX_SECONDS:
        raise ValueError("Voice reference must provide one to thirty seconds of decoded audio.")
    return np.frombuffer(completed.stdout, "<i2").astype(np.float32) / 32768


def _trim(audio):
    import numpy as np
    frame = 441  # 20 ms
    if len(audio) < frame * 10 or not np.isfinite(audio).all():
        raise ValueError("Reference voice audio is too short or invalid.")
    frames = audio[:len(audio)//frame*frame].reshape(-1, frame)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    if rms.max() < .002:
        raise ValueError("Reference voice sample is silent.")
    active = np.flatnonzero(rms > max(.002, float(rms.max())*.06))
    if not len(active):
        raise ValueError("No active audio in the reference.")
    trimmed = audio[max(0, (active[0]-3)*frame):min(len(audio), (active[-1]+4)*frame)]
    if len(trimmed) < SAMPLE_RATE:
        raise ValueError("Reference must contain at least one second of active audio.")
    return trimmed


def _wav_bytes(out):
    import numpy as np
    if not 0 < len(out) <= MAX_SECONDS * SAMPLE_RATE or not np.isfinite(out).all():
        raise ValueError("The neural voice returned invalid or oversized audio.")
    peak = float(np.max(np.abs(out)))
    if peak < .0001:
        raise ValueError("The neural voice returned silent audio.")
    pcm = (np.clip(out * min(2., .88/peak), -1., 1.) * 32767).round().astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()


def pronunciation_text(text: str) -> str:
    """Local speech-only corrections, shared with the handmade synthesizer.

    The pinned Piper phonemizer mispronounces MOCHI /mɑːtʃaɪ/. Mowchee
    preserves the owner's approved pronunciation. Keep the original chat.
    """
    from .speech_text import normalize_measurements, plain_speech
    text = normalize_measurements(plain_speech(text))
    return re.sub(r"\bmochi\b", "Mowchee", text, flags=re.IGNORECASE)


def load_local_onnx_runtime():
    """Set the startup opt-out before either readiness or inference imports ORT."""
    # Official ORT builds can initialize native telemetry before its Python
    # disable_telemetry_events() API is callable. See ONNX Runtime
    # docs/Privacy.md (Disabling Telemetry). The runtime API additionally
    # suppresses non-essential events on builds using older telemetry backends.
    if "onnxruntime" in sys.modules and os.environ.get("ORT_DISABLE_TELEMETRY") != "1":
        raise ValueError("Restart MOCHI before loading Piper; ONNX Runtime was already initialized without the startup privacy opt-out.")
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime as ort
    ort.disable_telemetry_events()
    return ort


class LocalPiper:
    """A clear, CPU-only base voice; no conversion model or references needed."""

    def __init__(self, directory: Path, locale="en"):
        self.locale=locale
        for asset in piper_assets(locale):
            if not _verified(directory / asset.file, asset):
                raise ValueError(f"Piper asset missing or invalid: {asset.file}")
        ort = load_local_onnx_runtime()
        import numpy as np
        from piper_tts import PiperConfig, PiperVoice, SynthesisConfig
        # The exact official config hash was verified above; no remote
        # phonemizer or English voice may substitute for Italian.
        stem=PIPER_MODELS[locale]
        config = json.loads((directory / (stem+".onnx.json")).read_text("utf-8"))
        if (config.get("phoneme_type") != "espeak" or config["audio"]["sample_rate"] != SAMPLE_RATE
                or locale=="it" and (config.get("espeak",{}).get("voice")!="it"
                                      or config.get("language",{}).get("code")!="it_IT")):
            raise ValueError("Unsupported local Piper configuration.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(3, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        self.piper = PiperVoice(
            config=PiperConfig.from_dict(config),
            session=ort.InferenceSession(str(directory / (stem+".onnx")),
                                        sess_options=options, providers=["CPUExecutionProvider"]),
            download_dir=directory,
        )
        self.syn_config = SynthesisConfig
        self.np = np

    def base(self, text, rate):
        np = self.np
        chunks = []
        frames = 0
        settings = self.syn_config(length_scale=1. / rate, sentence_silence=clear_voice_identity()["sentence_silence"])
        if self.locale=="it":
            from .speech_text import plain_speech
            speech=plain_speech(text)  # no English measurement or pronunciation substitutions
        else:
            speech=pronunciation_text(text)
        for chunk in self.piper.synthesize(speech, syn_config=settings):
            if chunk.sample_rate != SAMPLE_RATE:
                raise ValueError("Unexpected sample rate from Piper.")
            x = np.asarray(chunk.audio_float_array, dtype=np.float32).reshape(-1)
            frames += len(x)
            if frames > SAMPLE_RATE * MAX_SECONDS:
                raise ValueError("OpenVoice speech is too long. Split into shorter phrases.")
            chunks.append(x)
        if not chunks or frames < 1024:
            raise ValueError("Piper did not generate usable speech.")
        audio = np.concatenate(chunks)
        if not np.isfinite(audio).all():
            raise ValueError("Piper returned invalid audio.")
        return np.clip(audio, -1, 1)

    def synthesize(self, text, rate):
        return _wav_bytes(self.base(text, rate))


def _piper_engine(directory,locale="en"):
    global _PIPER, _PIPER_KEY
    result = status(directory)
    if locale not in PIPER_MODELS:
        raise ValueError("This language has no supported local Piper voice.")
    if locale=="it" and not result["piper_italian_ready"]:
        raise ValueError("Italian Piper voice is not installed. Choose Install Italian Piper voice. No English voice was substituted.")
    if locale=="en" and not result["piper_ready"]:
        raise ValueError("Piper is not set up. Close MOCHI and run MOCHI.bat --setup-piper once while online, or explicitly choose the original synthesizer.")
    key = (locale, tuple((str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns)
                for p in (directory/a.file for a in piper_assets(locale))))
    if _PIPER_KEY != key:
        _PIPER = None
        _PIPER_KEY = None
        _PIPER = LocalPiper(directory,locale=locale) if locale!="en" else LocalPiper(directory)
        _PIPER_KEY = key
    return _PIPER


class LocalOpenVoice:
    """CPU-only converter, lazily loaded only for the reference voice."""

    def __init__(self, directory: Path, refs: tuple[Path, Path]):
        verify_assets(directory)
        import numpy as np
        import torch
        self.np, self.torch = np, torch
        self.piper_engine = _piper_engine(directory)

        # The only imported vendored modules are the tensor converter and its
        # model layers; the upstream Gradio/OpenAI/Whisper/network demos are
        # never imported or run.
        root = vendor_root()
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from openvoice.models import SynthesizerTrn
        cfg = json.loads((directory / "converter.json").read_text("utf-8"))
        d = cfg["data"]
        if cfg.get("_version_") != "v2" or d != {
            "sampling_rate": SAMPLE_RATE, "filter_length": 1024, "hop_length": 256,
            "win_length": 1024, "n_speakers": 0,
        }:
            raise ValueError("Unsupported OpenVoice V2 converter configuration.")
        self.converter = SynthesizerTrn(len(cfg.get("symbols", [])), d["filter_length"] // 2 + 1,
                                        n_speakers=d["n_speakers"], **cfg["model"]).cpu().eval()
        # Exact official checkpoint hash above; no arbitrary pickle execution.
        state = torch.load(directory / "converter.pth", map_location="cpu", weights_only=True)
        self.converter.load_state_dict(state["model"], strict=True)
        del state
        self.window = torch.hann_window(1024)
        with torch.inference_mode():
            self.target = torch.stack([self._embedding(_decode_reference(p)) for p in refs]).mean(0)
            # Use the same local base voice for its source embedding. The words
            # are fixed calibration text, not the user's conversation.
            calibration = self.piper_engine.base("Hello, I am a local speech synthesizer. The quick brown fox jumps over the lazy dog. Would you like me to explain that again?", 1.)
            self.source = self._embedding(calibration)

    def _spec(self, audio):
        # Equivalent to upstream spectrogram_torch for the pinned V2 settings;
        # complex STFT avoids deprecated return_complex=False. No librosa or
        # additional language/recognition dependency is needed.
        torch = self.torch
        y = torch.from_numpy(audio.copy()).float().unsqueeze(0)
        y = torch.nn.functional.pad(y.unsqueeze(1), (384, 384), mode="reflect").squeeze(1)
        spec = torch.stft(y, 1024, hop_length=256, win_length=1024,
                          window=self.window, center=False, normalized=False,
                          onesided=True, return_complex=True)
        return (spec.abs().square() + 1e-6).sqrt()

    def _embedding(self, audio):
        return self.converter.ref_enc(self._spec(_trim(audio)).transpose(1, 2)).unsqueeze(-1).detach()

    def synthesize(self, text, rate, strength=DEFAULT_STRENGTH, noise=DEFAULT_CONVERSION_NOISE):
        np, torch = self.np, self.torch
        audio = self.piper_engine.base(text, rate)
        with torch.inference_mode():
            spec = self._spec(audio)
            lengths = torch.tensor([spec.size(-1)], dtype=torch.long)
            target = self.target * strength + self.source * (1 - strength)
            out = self.converter.voice_conversion(spec, lengths, sid_src=self.source, sid_tgt=target,
                                                  tau=noise)[0][0, 0].cpu().numpy()
        return _wav_bytes(out)


def _engine(directory):
    global _ENGINE, _ENGINE_KEY
    result = status(directory)
    if not result["ready"]:
        raise ValueError(result["message"])
    refs = sample_paths()
    # Regenerate embeddings if user replaces a reference. Assets are verified
    # at first load or after changes; no audio or embedding is persisted.
    fingerprints = tuple((str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns)
                         for p in (*refs, *(directory / a.file for a in ASSETS)))
    key = (str(directory.resolve()), fingerprints)
    if _ENGINE_KEY != key:
        _ENGINE = None
        _ENGINE_KEY = None
        _ENGINE = LocalOpenVoice(directory, refs)
        _ENGINE_KEY = key
    return _ENGINE


_USE_DEFAULT_RATE = object()

def synthesize(directory: Path, text, *, rate=_USE_DEFAULT_RATE, engine="openvoice", strength=DEFAULT_STRENGTH, noise=DEFAULT_CONVERSION_NOISE, locale="en") -> bytes:
    """Read-only speech operation. No setup, downloader or cloud API path."""
    if rate is _USE_DEFAULT_RATE:
        rate = default_rate(engine)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise ValueError(f"OpenVoice needs 1 to {MAX_TEXT} characters per request.")
    if type(rate) not in (int,float) or not .75 <= rate <= 1.3:
        raise ValueError("OpenVoice speaking speed must be 0.75–1.30.")
    if engine not in ("openvoice", "piper"):
        raise ValueError("Unknown neural speech engine.")
    if locale not in PIPER_MODELS or (locale!="en" and engine!="piper"):
        raise ValueError("Only English and installed Italian Piper speech are supported.")
    if (type(strength) not in (int, float) or not 0 <= strength <= 1 or
            type(noise) not in (int, float) or not 0 <= noise <= .5):
        raise ValueError("Reference strength must be 0–1 and conversion noise 0–0.5.")
    with _ENGINE_LOCK:
        try:
            if engine == "piper":
                voice=_piper_engine(Path(directory),locale=locale) if locale!="en" else _piper_engine(Path(directory))
                return voice.synthesize(text, float(rate))
            return _engine(Path(directory)).synthesize(text, float(rate), float(strength), float(noise))
        except (ImportError, OSError, RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            print(f"Local OpenVoice failed: {type(error).__name__}: {error}", flush=True)
            raise ValueError("The neural voice could not synthesize locally. Check the MOCHI console or rerun the explicit --setup-piper or --setup-openvoice command for your selected voice; you can select the original voice instead.") from error
