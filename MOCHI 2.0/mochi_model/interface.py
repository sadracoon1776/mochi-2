"""Serve the primary Mochi-2 Interface.html UI and connect it to MOCHI’s local backend."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

from . import backup, face, panel, pats, rehab_panel, server

PACKAGE = Path(__file__).resolve().parent
NAME = "Mochi-2 Interface.html"
# Canonical UI lives at repository root; the second path supports packaged installs.
PLACES = (PACKAGE.parent.parent / NAME, PACKAGE.parent / NAME)
Base = server.MochiHandler


class InterfaceHandler(Base):
    def _send_page(self):
        found = next((path for path in PLACES if path.is_file()), None)
        if found is None:
            return super()._send_page()
        head, tag, tail = found.read_bytes().rpartition(b"</body>")
        if not tag:
            return super()._send_page()
        scripts = b"<script>\n" + server.speech_script() + b"</script>"
        scripts += b"".join(b"<script>\n" + (PACKAGE / name).read_bytes() + b"</script>"
                            for name in ("bridge.js", "pats.js", "extras.js"))
        page = head + scripts + tag + tail
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(page)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path not in ("/classic", "/mood"):
            return super().do_GET()
        if not self._request_allowed():
            return
        if path == "/classic":
            return Base._send_page(self)
        try:
            emotion = face.expression(self.application, server.AGENT_ID)
        except Exception:  # a face is never worth failing a reply over
            emotion = None
        return self._send_json(200, {"emotion": emotion})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/panel", "/pat"):
            return super().do_POST()
        if not self._request_allowed():
            return
        if self._origin():  # an extension may chat, but only this page records decisions
            return self._send_json(403, {"error": "origin_not_allowed"})
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            return self._send_json(415, {"error": "content_type_must_be_application_json"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= server.MAX_BODY_BYTES:
                return self._send_json(413, {"error": "request_too_large_or_empty"})
            body = json.loads(self.rfile.read(size).decode("utf-8"))
            prompt = body["zone" if path == "/pat" else "prompt"]
            if not isinstance(prompt, str) or len(prompt) > 8000:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self._send_json(400, {"error": "expected_prompt"})
        if path == "/pat":
            return self._send_json(200, {"noted": pats.record(self.application, server.AGENT_ID, prompt)})
        try:
            lab = rehab_panel.handle_result(self.application, prompt)
            if lab is not None:
                return self._send_json(200, {"text": lab.text, "lab_actions": lab.actions})
            reply = backup.handle(self.application, prompt)
            if reply is None:
                reply = pats.handle(self.application, server.AGENT_ID, prompt)
            if reply is None:
                reply = panel.handle(self.application, server.AGENT_ID, prompt)
        except (ValueError, KeyError, PermissionError) as error:
            return self._send_json(400, {"error": str(error)})
        except Exception:  # includes a copy that failed, such as a full disk
            return self._send_json(503, {"error": "application_request_failed"})
        return self._send_json(200, {"text": reply})


def main():
    server.MochiHandler = InterfaceHandler  # server.main() builds its server from this name
    return server.main()


if __name__ == "__main__":
    raise SystemExit(main())
