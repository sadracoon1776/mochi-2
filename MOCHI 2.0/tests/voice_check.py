"""Set up voice and PDF reading for real, then check them. Windows only, run by hand.

A Windows voice speaks a sentence into a file and MOCHI turns it back into text.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mochi_model import documents, voice  # noqa: E402

SENTENCE = "what is the name of my dog"
SPEAK = """Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,
  [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$voice.SetOutputToWaveFile('{path}', $format)
$voice.Speak('{sentence}')
$voice.Dispose()"""


def pdf(text):
    """The smallest one-page PDF that holds a line of text."""
    stream = f"BT /F1 24 Tf 40 700 Td ({text}) Tj ET"
    parts = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
             "/Resources << /Font << /F1 5 0 R >> >> >>",
             f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
             "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = "%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{part}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    return (out + f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n{table}"
            f"trailer\n<< /Size {len(parts) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF").encode()


def main():
    with tempfile.TemporaryDirectory() as folder:
        data = Path(folder) / "voice"
        voice.setup(data)
        wav = Path(folder) / "said.wav"
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        SPEAK.format(path=wav, sentence=SENTENCE)], check=True)
        heard = voice.transcribe(data, wav.read_bytes())
        print(f"Said:  {SENTENCE}\nHeard: {heard}")
        documents.install_pdf()
        read = documents._extract("check.pdf", pdf("The shed key is blue."))
        print(f"PDF:   {read}")
        matched = len(set(heard.split()) & set(SENTENCE.split()))
        if matched < 5 or "shed key is blue" not in read:
            raise SystemExit("Voice or PDF reading did not work.")


if __name__ == "__main__":
    main()
