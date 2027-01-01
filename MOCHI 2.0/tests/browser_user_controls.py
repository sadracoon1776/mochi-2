"""Supplemental real browser activation of previously unclicked controls.

Uses the genuine local HTTP handlers, disposable synthetic data, a synthetic
microphone, and an explicit stub at the recognizer/model boundary. No owner
files, installed voice assets, credentials, external requests, or live model.
"""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import wave
from http.server import HTTPServer
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mochi.application import MochiApplication
from mochi_model import brain, interface, voice, neural_voice
from run import build_runtime


class NoModel:
    def __init__(self):
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        raise AssertionError("Unexpected model inference in control audit")


def validate_recording(_data, raw):
    with wave.open(io.BytesIO(raw), "rb") as stream:
        assert stream.getnchannels() == 1
        assert stream.getsampwidth() == 2
        assert stream.getframerate() == 16000
        assert stream.getnframes() > 0
    return "What is seven plus eight?"


def synthetic_voice(*args, **kwargs):
    audio = io.BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(22050)
        stream.writeframes(b"\x01\x00" * 2048)
    return audio.getvalue()


def main():
    with tempfile.TemporaryDirectory(prefix="release-user-controls-") as temp, \
         patch.dict(os.environ, {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1", "MOCHI_OLLAMA_MODEL": ""}), \
         patch.object(voice, "transcribe", side_effect=validate_recording) as recognize, \
         patch.object(neural_voice, "synthesize", side_effect=synthetic_voice) as speech:
        data = Path(temp)
        app = MochiApplication(build_runtime(data))
        adapter = NoModel()
        app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                          adapter=brain.BrainAdapter(adapter), consent=True,
                          operator_authorized=True, declared_capabilities=["text_generation"])
        app.model_info = {"provider": "local", "model": "native-fixture"}
        server = HTTPServer(("127.0.0.1", 0), type("UserControlHandler", (interface.InterfaceHandler,), {"application": app}))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, executable_path=os.environ.get("MOCHI_TEST_CHROMIUM") or None,
                    args=["--no-sandbox", "--enable-unsafe-swiftshader", "--disable-background-networking",
                          "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                          "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"])
                page = browser.new_page(viewport={"width": 1366, "height": 850},
                                        permissions=["microphone", "clipboard-read", "clipboard-write"])
                errors, external = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))

                def route(request):
                    if request.request.url.startswith((url + "/", "data:", "blob:")):
                        request.continue_()
                    else:
                        external.append(request.request.url)
                        request.abort()

                page.route("**/*", route)
                page.goto(url + "/classic", wait_until="domcontentloaded")
                for label, prompt in (("Help", "help"), ("Memory", "what do you remember"),
                                      ("Ask me", "ask me"), ("Collective", "collective help")):
                    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/chat")) as reply:
                        page.get_by_role("button", name=label, exact=True).click()
                    assert reply.value.ok and reply.value.request.post_data_json["prompt"] == prompt
                    assert reply.value.json().get("text")
                    expect(page.locator("#log .msg.mochi").last).not_to_have_text("Thinking...")

                toggle = page.locator("#aloud")
                expect(toggle).to_have_attribute("aria-pressed", "false")
                toggle.click()
                expect(toggle).to_have_attribute("aria-pressed", "true")
                toggle.click()
                expect(toggle).to_have_attribute("aria-pressed", "false")
                with page.expect_file_chooser() as chooser:
                    page.locator("#file-button").click()
                with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/document")) as upload:
                    chooser.value.set_files({"name": "release-fixture.txt", "mimeType": "text/plain",
                                             "buffer": b"Synthetic release fixture, no owner data."})
                assert upload.value.ok
                expect(page.locator("#log")).to_contain_text("release-fixture.txt")
                talk = page.locator("#talk")
                talk.click()
                expect(talk).to_have_text("Stop", timeout=15000)
                page.wait_for_timeout(1600)  # capture at least one real bounded MediaRecorder chunk
                # Hold the real transcription HTTP request and try the send
                # and Clear controls in the same browser while it is pending.
                held, competing = [], []
                def hold(record):
                    held.append(record)
                def observe(record):
                    if record.method == "POST" and record.url.endswith("/chat"):
                        competing.append(record.post_data_json["prompt"])
                page.route("**/listen", hold)
                page.on("request", observe)
                talk.click()
                for _ in range(100):
                    if held: break
                    page.wait_for_timeout(50)
                assert len(held) == 1
                box = page.locator("#box")
                box.fill("This draft must not disappear")
                page.locator("#send").click()
                page.locator("#clear").click()
                page.wait_for_timeout(100)
                assert not competing, ("A chat or Clear escaped the microphone lane", competing)
                expect(box).to_have_value("This draft must not disappear")
                with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/listen"), timeout=30000) as heard:
                    held[0].continue_()
                page.unroute("**/listen", hold)
                assert heard.value.ok and heard.value.json()["text"] == "What is seven plus eight?"
                expect(box).to_have_value("This draft must not disappear")
                page.remove_listener("request", observe)
                expect(talk).to_have_text("Talk")
                expect(page.locator("#log .msg.mochi").last).to_contain_text("15", timeout=15000)
                recognize.assert_called_once()

                # Legacy voice controls use exactly the shared Player. The
                # fixture returns a valid WAV, not a claim about live voices.
                page.locator("details > summary").filter(has_text="Voice settings").click()
                page.get_by_role("button", name="Restore approved clear voice", exact=True).click()
                expect(page.get_by_label("Speech engine")).to_have_value("piper")
                for caption in ("Vowel practice preview", "Vowels in sentences"):
                    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/speak")) as played:
                        page.get_by_role("button", name=caption, exact=True).click()
                    assert played.value.ok and played.value.request.post_data_json["engine"] == "piper"
                page.get_by_role("button", name="Use original oscillator", exact=True).click()
                expect(page.get_by_label("Speech engine")).to_have_value("formant")
                with page.expect_download() as downloaded:
                    page.get_by_role("button", name="Save voice profile", exact=True).click()
                assert downloaded.value.suggested_filename == "mochi-voice-profile.json"
                profile = json.loads(Path(downloaded.value.path()).read_text(encoding="utf-8"))
                assert set(profile) == {"format", "settings", "excitation"}
                assert profile["excitation"] is None
                page.goto(url + "/", wait_until="domcontentloaded")
                expect(page.locator("#chatInput")).to_be_visible()
                zones = page.locator("#mochiHotspots [data-zone]")
                expect(zones.first).to_be_visible()
                # The JS-generated head control exists only with the live
                # animation renderer. Exercise it where present, and report
                # absence separately rather than inventing an extra click.
                count = zones.count()
                assert count in (21, 22), count
                posts = []
                page.on("request", lambda r: posts.append(r.post_data_json["zone"])
                        if r.method == "POST" and r.url.endswith("/pat") else None)
                page.evaluate("""window.__mochiAuditClicks=[];window.addEventListener('click',event=>{
                    const b=event.target.closest('[data-zone]');if(b)window.__mochiAuditClicks.push({zone:b.dataset.zone,trusted:event.isTrusted});},true)""")
                expected = []
                for zone in zones.all():
                    expected.append(zone.get_attribute("data-zone"))
                    zone.focus()
                    zone.press("Enter")
                actual = page.evaluate("window.__mochiAuditClicks")
                assert [row["zone"] for row in actual] == expected and all(row["trusted"] for row in actual), actual
                friendly = [zone for zone in expected if zone in ("head", "forehead", "ear-left", "ear-right",
                             "cheek-left", "cheek-right", "hand-left", "hand-right")]
                for _ in range(50):
                    if len(posts) >= len(friendly): break
                    page.wait_for_timeout(50)
                assert posts == friendly, (posts, friendly)

                # Copy is a shared local component with different results per
                # tool. Assert actual clipboard content, not just a click.
                board = page.locator("#mochi-mini-desktop")
                copy_tools = ("Dictionary", "Academy", "Help", "Review", "Skills", "Objectives", "Handoff",
                              "Workspace", "Memory Compiler", "Convert", "Rehabilitation Lab", "Brain", "Notes", "Translation")
                for label in copy_tools:
                    page.get_by_role("button", name=label, exact=True).click()
                    if label == "Dictionary":
                        board.get_by_label("Word or term").fill("apple")
                        board.get_by_role("button", name="Look up", exact=True).click()
                    elif label == "Academy":
                        board.get_by_label("Local library reference").select_option(label="On Liberty")
                        board.get_by_role("button", name="Open selected", exact=True).click()
                    elif label == "Notes":
                        board.get_by_label("Note to remember").fill("I store a synthetic orange test token on the shelf.")
                        board.get_by_role("button", name="Remember", exact=True).click()
                    elif label == "Translation":
                        board.get_by_label("Text source language").select_option("it")
                        board.get_by_label("Text target language").select_option("english")
                        board.get_by_label("Text to translate").fill("Buon anno!")
                        board.get_by_role("button", name="Translate text", exact=True).click()
                    else:
                        command = {"Help": "Show command reference", "Workspace": "Workspace guide",
                                   "Memory Compiler": "Compiler overview", "Convert": "Conversion help",
                                   "Rehabilitation Lab": "Open lab guide", "Brain": "Brain status"}.get(label)
                        if command:
                            board.get_by_role("button", name=command, exact=True).click()
                    copy = board.get_by_role("button", name="Copy", exact=True)
                    expect(copy).to_be_visible(timeout=15000)
                    expect(page.locator("#chatForm")).not_to_have_attribute("aria-busy", "true", timeout=15000)
                    expect(board.locator(".desktop-text")).not_to_have_text("Waiting for the local tool to finish.", timeout=15000)
                    text = board.locator(".desktop-text").text_content()
                    copy.click()
                    expect(board.get_by_role("button", name="Copied", exact=True)).to_be_visible()
                    copied = page.evaluate("navigator.clipboard.readText()")
                    assert copied.replace("\r\n", "\n") == text.replace("\r\n", "\n"), (label, repr(copied[:150]), repr(text[:150]))
                    board.get_by_role("button", name="Close tool").click()
                page.get_by_role("button", name="Voice settings", exact=True).click()
                board.get_by_role("button", name="Reset voice identity", exact=True).click()
                expect(board.get_by_label("Speech engine")).to_have_value("formant")
                with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/speak")) as played:
                    board.get_by_role("button", name="Vowel practice preview", exact=True).click()
                assert played.value.ok and played.value.request.post_data_json["engine"] == "formant"
                assert speech.call_count == 2
                assert adapter.calls == 0, adapter.calls
                assert not errors, errors
                assert not external, external
                browser.close()
                print(f"PASS: classic controls, synthetic mic/real WAV transport, voice profile export, {count} available portrait keyboard activations, {len(copy_tools)} functional clipboard actions; no external/model calls. Head control present: {count == 22}.")
        finally:
            server.shutdown()
            thread.join(timeout=4)
            server.server_close()


if __name__ == "__main__":
    main()
