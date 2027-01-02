"""Serve the primary Mochi-2 Interface.html UI and connect it to MOCHI’s local backend."""
from __future__ import annotations

from pathlib import Path
import threading

from . import backup, brain, capabilities, consent, ollama_install, consolidation_panel, face, local_clock, packs, panel, pats, portrait, rehab_panel, server, talk, wardrobe

PACKAGE = Path(__file__).resolve().parent
NAME = "Mochi-2 Interface.html"
# Canonical UI lives at repository root; the second path supports packaged installs.
PLACES = (PACKAGE.parent.parent / NAME, PACKAGE.parent / NAME)
Base = server.MochiHandler


# The canonical illustrated HTML embeds a large sprite collection and its own
# avatar renderer. Integrate the shared audio clock at the existing mouth
# animation hook when serving that page; never replace its art or renderer.
_TEXT_MOUTH = b"""   // syllables: closed, small, wide, small... swapped instantly, like a blink
   let speaking=null;
   if(now<talkUntil&&!reaction&&['resting','serene','curious_thought'].includes(name)){
    const step=['talk1','talk2','talk1',null,'talk1',null][Math.floor((now-talkFrom)*8)%6];
    if(step)speaking=face(idle&&IDLE[idle.name].face||'',0,step);}"""
_AUDIO_MOUTH = b"""   // Real local WAV playback clock: lip shapes follow audible amplitude,
   // never the appearance of a text bubble or the time spent generating audio.
   let speaking=null;
   const speechFrame=window.MochiSpeech?.lipFrame?.();
   if(speechFrame){
    if(speechFrame.shape)speaking=face(reaction?reaction.type:(idle&&IDLE[idle.name].face||''),reaction?reaction.side:0,speechFrame.shape);
   }else if(now<talkUntil&&!reaction&&['resting','serene','curious_thought'].includes(name)){
    const step=['talk1','talk2','talk1',null,'talk1',null][Math.floor((now-talkFrom)*8)%6];
    if(step)speaking=face(idle&&IDLE[idle.name].face||'',0,step);}
   const lipState=speaking?(speechFrame?.shape||'talk1'):'closed';
   if(wrap.dataset.mochiLip!==lipState)wrap.dataset.mochiLip=lipState;"""


def wire_avatar_voice(page: bytes) -> bytes:
    """Apply the single reviewed hook to the served illustration.

    Only a matching canonical renderer is modified. A changed/custom HTML
    retains its original behavior rather than applying an unreviewed patch.
    """
    source, target = _TEXT_MOUTH, _AUDIO_MOUTH
    if page.count(source) != 1:
        source, target = source.replace(b"\n", b"\r\n"), target.replace(b"\n", b"\r\n")
        if page.count(source) != 1:
            return page
    return (page.replace(source, target, 1)
                .replace(b"if(!on){reaction=null;canvas.style.transform='';return;}",
                         b"if(!on){reaction=null;canvas.style.transform='';if(wrap.dataset.mochiLip!=='closed')wrap.dataset.mochiLip='closed';return;}", 1)
                .replace(b"else if(now<talkUntil){if(idle&&idle.name!=='doze')idle=null;}",
                         b"else if((window.MochiSpeech?.lipFrame?.().active??(now<talkUntil))){if(idle)idle=null;}", 1))


class InterfaceHandler(Base):
    def _send_page(self):
        found = next((path for path in PLACES if path.is_file()), None)
        if found is None:
            return super()._send_page()
        page = portrait.wire_sakura(portrait.wire_avatar_frames(wire_avatar_voice(found.read_bytes())))
        page = wardrobe.wire_wardrobe(page, wardrobe.outfit_from_path(self.path))
        head, tag, tail = page.rpartition(b"</body>")
        if not tag:
            return super()._send_page()
        scripts = b"<script>\n" + server.speech_script() + b"</script>"
        scripts += b"".join(b"<script>\n" + (PACKAGE / name).read_bytes() + b"</script>"
                            for name in ("hud_i18n.js", "desktop.js", "bridge.js", "pats.js", "extras.js", "sakura.js", "layout.js"))
        page = head + scripts + tag + tail
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        try:
            self.end_headers()
            self.wfile.write(page)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # a wardrobe switch or closed tab cancelled the local page load

    def do_GET(self):
        path = self._request_path()
        if path is None:
            return
        if path not in ("/classic", "/mood", "/connectors", "/temperament", "/clock", "/library"):
            return super().do_GET()
        if not self._request_allowed():
            return
        if path == "/classic":
            return Base._send_page(self)
        if path == "/library":
            if self._origin():
                return self._send_json(403, {"error":"origin_not_allowed"})
            from . import academy
            try:
                # No pack import, source copying, model call or user-memory
                # write. The selected reader verifies its own original.
                books=[{"id":b["id"],"title":b["title"],"kind":"academy"} for b in academy.catalog().values()]
                originals=[{"id":ident,"title":title,"kind":"original","sections":packs.ORIGINAL_BOOKS[ident][4]=="TEXT"}
                           for ident,title in packs.ORIGINAL_TITLES.items()]
                bundles=[{"id":ident,"title":item[0],"kind":"pack","state":
                          "local-copy" if packs._present_target(self.application,ident) else
                          "disabled" if packs._mount_disabled(self.application,ident) else "bundled"}
                         for ident,item in packs.BUNDLED_PACKS.items()]
                return self._send_json(200,{"books":books+originals,"packs":bundles,"direct_read":True})
            except (OSError,ValueError,KeyError,TypeError):
                return self._send_json(503,{"error":"local_library_unavailable"})
        if path == "/clock":
            if self._origin():
                return self._send_json(403, {"error":"origin_not_allowed"})
            return self._send_json(200,local_clock.clock_for(self.application).status())
        if path == "/temperament":
            if self._origin():
                return self._send_json(403, {"error": "origin_not_allowed"})
            return self._send_json(200, self.application.temperament.read())
        if path == "/connectors":
            if self._origin():
                return self._send_json(403, {"error": "origin_not_allowed"})
            try:
                return self._send_json(200, self._connector_status())
            except (ValueError, AttributeError):
                return self._send_json(503, {"error": "connector_status_unavailable"})
        try:
            emotion = face.expression(self.application, server.AGENT_ID)
        except Exception:  # a face is never worth failing a reply over
            emotion = None
        return self._send_json(200, {"emotion": emotion})

    def _connector_status(self):
        config=brain.connector_status(self.application,server.AGENT_ID)
        setup=ollama_install.setup_status(self.server)
        return {**config,"ollama_setup":setup,"capability_schema":capabilities.SCHEMA,
                "capabilities":capabilities.connector_rows(self.application,server.AGENT_ID,config,setup)}

    def _launch_ollama_setup(self,body):
        if set(body)!={"action","platform","cloud_key","confirm","session_id"}:
            return self._send_json(400,{"error":"Explicit platform and setup confirmation required."})
        self.application.validate_readonly_session(server.AGENT_ID,body["session_id"])
        result=ollama_install.launch_setup(self.server,self.application,server.AGENT_ID,
                           platform=body["platform"],cloud_key=body["cloud_key"],confirmation=body["confirm"])
        return self._finish_setup_handoff(result)

    def _launch_piper_setup(self,body):
        if set(body) not in ({"action","confirm","session_id"},{"action","confirm","session_id","locale"}):
            return self._send_json(400,{"error":"Explicit Piper setup confirmation required."})
        self.application.validate_readonly_session(server.AGENT_ID,body["session_id"])
        result=ollama_install.launch_piper_setup(self.server,self.application,server.AGENT_ID,confirmation=body["confirm"],locale=body.get("locale","en"))
        return self._finish_setup_handoff(result)

    def _finish_setup_handoff(self,result):
        # Only after a distinct trusted setup process has launched: acknowledge
        # and gracefully stop this server, preserving its current lock and stores.
        self._send_json(200,result,close=True)
        stop=getattr(self.server,"local_stop_event",None)
        if stop is not None:
            stop.set()
        else:
            # BaseServer.shutdown must run outside the serving thread.
            threading.Thread(target=self.server.shutdown,daemon=True).start()

    def _configure_connectors(self):
        try:
            body = self._read_json(2048, size_error="connector_request_too_large_or_empty")
            action = body.get("action")
            if action in {"install_ollama","install_piper"}:
                try:
                    return self._launch_ollama_setup(body) if action=="install_ollama" else self._launch_piper_setup(body)
                except ValueError:
                    return self._send_json(400,{"error":"Setup requires explicit confirmation and a supported launch; it may already be starting."})
                except PermissionError:
                    return self._send_json(403,{"error":"Automatic setup is unavailable for this platform, owner or launch mode."})
                except OSError:
                    return self._send_json(503,{"error":"Setup could not start. The current MOCHI session remains available; retry or use the manual launcher."})
            if action == "enable_api_key" and set(body) <= {"action", "key"}:
                try:
                    brain.configure_api_key(self.application, server.AGENT_ID, True, body.get("key"))
                except ValueError:
                    return self._send_json(400,{"error":"Enter a direct Ollama API key from your Ollama account, not an SSH public or private key. Local Ollama needs no key."})
                return self._send_json(200,self._connector_status())
            if action == "disable_api_key" and set(body) == {"action"}:
                brain.configure_api_key(self.application, server.AGENT_ID, False)
                return self._send_json(200,self._connector_status())
            if action == "check_local" and set(body)=={"action"}:
                brain.check_local_connection(self.application,server.AGENT_ID)
                return self._send_json(200,self._connector_status())
            if action == "select_local" and set(body) == {"action", "model"}:
                model = body["model"]
                if not isinstance(model, str) or not brain.MODEL_NAME.fullmatch(model):
                    raise ValueError("Enter the name of an installed local model.")
                brain.select(self.application, server.AGENT_ID, model)
            elif action == "native" and set(body) == {"action"}:
                brain.select(self.application, server.AGENT_ID)
            else:
                raise ValueError("Unknown connector settings operation.")
            return self._send_json(200, self._connector_status())
        except server.RequestBodyError as error:
            return self._body_error(error)
        except PermissionError:
            return self._send_json(403, {"error": "Connector is disabled or offline lock is active."})
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            # Avoid echoing malformed payloads or secrets to a browser or log.
            return self._send_json(400, {"error": "Connector settings rejected. Check the local model name or API key."})
        except Exception:
            return self._send_json(503, {"error": "Connector configuration unavailable."})

    def do_POST(self):
        path = self._request_path()
        if path is None:
            return
        if path not in ("/panel", "/pat", "/connectors", "/temperament", "/clock"):
            return super().do_POST()
        if not self._request_allowed():
            return
        if self._origin():  # an extension may chat, but only this page records decisions
            return self._reject_unread(403, {"error": "origin_not_allowed"})
        if not self._has_content_type("application/json"):
            return self._reject_unread(415, {"error": "content_type_must_be_application_json"})
        if path in ("/connectors", "/temperament", "/clock"):
            # Credential configuration is available only to the served primary
            # page. No extension, foreign origin, or Origin-less caller may set it.
            if (len(self.headers.get_all("Origin",[]))!=1
                    or self.headers.get("Origin") != f"http://{self.headers.get('Host', '')}"):
                return self._reject_unread(403, {"error": "same_origin_settings_required"})
            if path == "/clock":
                try:
                    body = self._read_json(512, size_error="invalid_clock_request")
                    if not isinstance(body,dict) or set(body)!={"zone"}:
                        raise ValueError("Expected a time zone.")
                    return self._send_json(200,local_clock.clock_for(self.application).configure(body["zone"]))
                except server.RequestBodyError as error:
                    return self._body_error(error)
                except (ValueError,TypeError,UnicodeDecodeError) as error:
                    return self._send_json(400,{"error":str(error)})
                except OSError:
                    return self._send_json(503,{"error":"Could not save local time zone."})
            if path == "/temperament":
                try:
                    body = self._read_json(4096, size_error="invalid_profile_size")
                    return self._send_json(200, self.application.temperament.save(body))
                except server.RequestBodyError as error:
                    return self._body_error(error)
                except (ValueError, TypeError, UnicodeDecodeError):
                    return self._send_json(400, {"error": "Every profile setting must be an integer from 0 to 100."})
                except OSError:
                    return self._send_json(503, {"error": "Could not save local temperament."})
            return self._configure_connectors()
        try:
            body = self._read_json()
            allowed = {"zone"} if path == "/pat" else {"prompt", "session_id"}
            if not isinstance(body, dict) or not set(body).issubset(allowed):
                raise ValueError
            prompt = body["zone" if path == "/pat" else "prompt"]
            if not isinstance(prompt, str) or len(prompt) > 8000:
                raise ValueError
        except server.RequestBodyError as error:
            return self._body_error(error)
        except (ValueError, KeyError, TypeError):
            return self._send_json(400, {"error": "expected_prompt"})
        try:
            if path == "/pat":
                return self._send_json(200, {"noted": pats.record(self.application, server.AGENT_ID, prompt)})
            # The primary HTML calls /panel before /chat. Validate a provided
            # conversation identity before any panel command can mutate state.
            # A null first-turn session preserves the existing panel semantics.
            session_id = body.get("session_id")
            if prompt.strip().casefold() == "lab self-check":
                self.application.validate_readonly_session(server.AGENT_ID, session_id)
                lab = rehab_panel.self_check(self.application, server.AGENT_ID)
                return self._send_json(200, {"text": lab.text, "lab_actions": lab.actions})
            if consolidation_panel.lifecycle_command(prompt) and talk.safety_decision(prompt):
                return self._send_json(200, {"text":None})  # ordinary chat safety response takes precedence
            if consolidation_panel.lifecycle_command(prompt):
                # Inventory and route preview do not create a conversation,
                # touch its latches, or save any candidate text.
                reply=consolidation_panel.lifecycle_handle(self.application,server.AGENT_ID,prompt,session_id)
                return self._send_json(200, {"text":reply})
            if backup.archive_readonly_command(prompt):
                self.application.validate_readonly_session(server.AGENT_ID,session_id)
                return self._send_json(200, {"text":backup.handle(self.application,prompt)})
            # Panel-first lookup must not bind a new conversation for a
            # read-only skill calculation. The chat boundary still checks
            # identity, protection, and the exact approved procedure.
            from . import infinity_pathways, infinity_skill_chain, text_tasks
            if (text_tasks.skill_invocation(prompt) or infinity_skill_chain.invocation(prompt)
                    or infinity_pathways.invocation(prompt)):
                self.application.validate_readonly_session(server.AGENT_ID,session_id)
                return self._send_json(200, {"text":None})
            if session_id is not None:
                session_id, _ = self.application._session(server.AGENT_ID, session_id)
            # Ordinary protected requests go through the same chat boundary
            # before any panel-specific handler can reveal or mutate data.
            if (consent.credential_disclosure(prompt) or consent.credential_request(prompt) or consent.internal_surface(prompt)
                    or talk.safety_decision(prompt) or talk.communication_context(prompt) is not None):
                return self._send_json(200, {"text": None})
            lab = rehab_panel.handle_result(self.application, prompt)
            if lab is not None:
                talk.cancel_recipe_source(server.AGENT_ID, session_id, self.application)
                return self._send_json(200, {"text": lab.text, "lab_actions": lab.actions})
            reply = backup.handle(self.application, prompt)
            if reply is None:
                reply = pats.handle(self.application, server.AGENT_ID, prompt)
            if reply is None:
                reply = panel.handle(self.application, server.AGENT_ID, prompt)
            if reply is not None:
                talk.cancel_recipe_source(server.AGENT_ID, session_id, self.application)
        except server.MemoryWriteFailure as error:
            server.observe_internal_fault(self.application, server.AGENT_ID,
                                          "memory_write_not_saved" if error.saved is False else "memory_write_unverified")
            return self._send_json(503,server.memory_failure_payload(error,body))
        except (ValueError, KeyError, PermissionError) as error:
            return self._send_json(400, {"error": str(error)})
        except Exception:  # includes a copy that failed, such as a full disk
            return self._send_json(503, {"error": "application_request_failed"})
        if isinstance(reply, packs.PrivateReference):
            session_id, _ = self.application._session(server.AGENT_ID, session_id)
            refs = self.application.session_references(server.AGENT_ID, session_id)
            if refs is not None:
                refs.pop("viewer_reference_source", None)
                refs.pop("packs", None)
            result = packs.reference_payload(self.application, server.AGENT_ID, session_id, reply)
            return self._send_json(200, {**result, "session_id": session_id})
        if reply is not None and session_id is not None:
            refs = self.application.session_references(server.AGENT_ID, session_id)
            if refs is not None:
                refs.pop("viewer_reference_source", None)
                refs.pop("packs", None)
        return self._send_json(200, {"text": reply})


def main():
    server.MochiHandler = InterfaceHandler  # server.main() builds its server from this name
    return server.main()


if __name__ == "__main__":
    raise SystemExit(main())
