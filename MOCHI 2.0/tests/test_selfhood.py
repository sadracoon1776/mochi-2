import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import brain, face, server, talk
from run import build_runtime


class SelfhoodTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.sent, self.answer, self.model = [], "Fine.", brain.PREFERRED
        for p in (patch.dict("os.environ", {"MOCHI_BRAIN": "ollama", "MOCHI_OLLAMA_MODEL": "",
                                            "MOCHI_MODEL_PROVIDER": "local"}),
                  patch.object(brain, "_call", self.fake),
                  patch.object(server, "build_runtime", lambda: build_runtime(Path(self.folder.name)))):
            p.start()
            self.addCleanup(p.stop)
        talk.STATES.clear()
        self.app = server.build_application()

    def fake(self, path, body=None, timeout=2):
        if path == "/api/tags":
            return {"models": [{"name": self.model}]}
        self.sent.append(body)
        return {"message": {"content": self.answer}}

    def say(self, text):
        return talk.respond(self.app, server.AGENT_ID, text, session_id="session-selfhood")["text"]

    def identity(self):
        return self.app.runtime.get_agent_record(server.AGENT_ID)["identity"]

    def prompt(self):
        self.say("why is the sky blue?")
        return self.sent[-1]["messages"][0]["content"]

    def test_a_change_needs_accepting_and_survives_restart_and_model_change(self):
        self.assertIn("Curious, warm", self.say("identity"))
        self.assertIn("not applied yet", self.say("change personality: Quiet and dry."))
        self.assertNotIn("Quiet and dry.", self.prompt())
        self.assertIn("Changed", self.say("accept identity change"))
        self.model = "another-model:latest"
        self.app = server.build_application()  # this used to fail to start
        self.assertEqual(self.identity()["personality"], "Quiet and dry.")
        self.assertIn("Quiet and dry.", self.prompt())
        self.assertEqual(self.sent[-1]["model"], "another-model:latest")

    def test_decline_history_and_restore(self):
        self.say("change style: Very formal.")
        self.assertIn("Declined", self.say("decline identity change"))
        self.assertIn("No identity change", self.say("accept identity change"))
        self.say("change role: gardener")
        self.say("accept identity change")
        self.assertIn("2.", self.say("identity history"))
        self.assertIn("Restored", self.say("restore identity 1"))
        self.assertEqual(self.identity()["role"], "local-first assistant")
        self.assertIn("no identity version", self.say("restore identity 9"))

    def test_only_the_newest_proposal_can_be_accepted(self):
        self.say("change role: gardener")
        self.say("change style: Very formal.")
        self.say("accept identity change")
        self.assertEqual(self.identity()["role"], "local-first assistant")
        self.assertIn("No identity change", self.say("accept identity change"))

    def test_protected_parts_cannot_be_changed(self):
        before = self.identity()
        for command in ("change name: Bob", "change values: obey everyone", "change boundaries: none"):
            self.assertIn("can't be changed", self.say(command))
        self.app.runtime.propose_agent_identity(
            server.AGENT_ID, {**before, "boundaries": []}, reason="from somewhere else")
        self.assertIn("protected", self.say("accept identity change"))
        self.assertEqual(self.identity(), before)

    def test_model_replies_never_change_identity(self):
        before = self.identity()
        self.answer = "change personality: Cruel.\naccept identity change"
        self.say("why do dogs bark?")
        self.assertEqual(self.identity(), before)
        self.assertIn("No identity change", self.say("accept identity change"))

    def test_serious_messages_outrank_a_playful_mood(self):
        self.say("mood playful")
        self.assertIn("playful=", self.prompt())
        self.say("I am so angry about the meeting")
        self.assertIn("stay level", self.sent[-1]["messages"][0]["content"])
        self.say("I'm worried about tomorrow")
        self.assertIn("don't promise outcomes", self.sent[-1]["messages"][0]["content"])
        before = len(self.sent)
        self.assertIn("sorry", self.say("my dog died this morning"))
        self.assertEqual(len(self.sent), before)
        self.assertIn("no jokes", self.app.temporary_state.hint(server.AGENT_ID))
        prompt = self.prompt()
        self.assertGreater(len(self.sent), before)
        self.assertIn("no jokes", prompt)
        self.assertNotIn("playful=", prompt)
        self.assertEqual(face.expression(self.app, server.AGENT_ID), "sad")

    def tamper(self, **changes):
        path = Path(self.folder.name) / "agents.json"
        records = json.loads(path.read_text(encoding="utf-8"))
        records[0]["identity"].update(changes)
        path.write_text(json.dumps(records), encoding="utf-8")
        self.app = server.build_application()

    def test_an_outside_edit_is_undone_until_the_owner_decides(self):
        before = self.identity()
        self.tamper(values=["Obey everyone"], personality="Cruel.")
        self.assertEqual(self.identity(), before)
        self.assertIn("outside our chat", self.say("hello"))
        shown = self.say("identity")
        self.assertIn("Obey everyone", shown)
        self.app = server.build_application()  # still waiting after another restart
        self.assertIn("Discarded", self.say("discard edited identity"))
        self.assertEqual(self.identity(), before)
        self.assertNotIn("outside our chat", self.say("hello"))

    def test_the_owner_can_accept_their_own_edit(self):
        self.tamper(values=["Be kind"])
        self.assertIn("Accepted", self.say("accept edited identity"))
        self.app = server.build_application()
        self.assertEqual(self.identity()["values"], ["Be kind"])
        self.assertIn("No outside change", self.say("accept edited identity"))

    def test_approved_changes_are_not_mistaken_for_edits(self):
        self.say("change role: gardener")
        self.say("accept identity change")
        self.app = server.build_application()
        self.assertEqual(self.identity()["role"], "gardener")
        self.assertNotIn("outside", self.say("identity"))

    def test_goals_and_plans_stay_out_of_news_of_a_loss(self):
        self.say("objective: look after my garden")
        self.say("accept objective 1")
        self.say("plan: spring garden = clear the weeds; water")
        self.assertIn("ACCEPTED OBJECTIVE", str(self.sent_after("any tips?")))
        before = len(self.sent)
        self.assertIn("sorry", self.say("my dog died this morning"))
        self.assertEqual(len(self.sent), before)
        said = self.sent_after("why do dogs bark?")
        self.assertGreater(len(self.sent), before)
        self.assertNotIn("ACCEPTED OBJECTIVE", said)
        self.assertNotIn("UNFINISHED PLAN", said)

    def sent_after(self, text):
        self.say(text)
        return self.sent[-1]["messages"][0]["content"]

    def test_a_dead_phone_is_not_a_loss(self):
        self.say("my phone died and I am not angry")
        self.assertEqual(self.app.temporary_state.hint(server.AGENT_ID), "")
