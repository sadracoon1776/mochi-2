"""Reference follow-ups and provenance use validated conversation scope."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, documents, packs, talk
from run import build_runtime
from tests.test_packs import pack


class Tiny:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class SessionReferenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.calls = []

        def fake(path, body=None, timeout=2):
            if path == "/api/tags":
                return {"models": [{"name": brain.PREFERRED}]}
            self.calls.append(body)
            return {"message": {"content": "A local provider answer."}}

        env = patch.dict("os.environ", {"MOCHI_BRAIN": "ollama", "MOCHI_OLLAMA_MODEL": "",
                                        "MOCHI_OFFLINE_LOCK": ""})
        net = patch.object(brain, "_call", fake)
        for mocked in (env, net):
            mocked.start()
            self.addCleanup(mocked.stop)
        talk.STATES.clear()
        self.app = MochiApplication(build_runtime(Path(temp.name)))
        for agent in ("mochi-local", "other-agent"):
            self.app.connect_agent(agent_id=agent, identity={"name": agent},
                                   adapter=brain.BrainAdapter(Tiny()), consent=True,
                                   operator_authorized=True, declared_capabilities=["text_generation"])
        self.app.context_sources.append(lambda a, m: brain.teachings(self.app, a, m))

    def say(self, text, session="session-alpha", agent="mochi-local"):
        return talk.respond(self.app, agent, text, session_id=session)["text"]

    def supplied_context(self):
        return self.calls[-1]["messages"][0]["content"]

    def test_actual_provider_context_carries_only_same_session_document(self):
        documents.add(self.app, "calibration.txt", b"The zephyr calibration phrase is orchid-93.")
        self.say("What is the zephyr calibration phrase?")
        self.assertIn("orchid-93", self.supplied_context())
        self.say("tell me more about that", "session-bravo")
        self.assertNotIn("orchid-93", self.supplied_context())
        self.say("tell me more about that", "session-other", "other-agent")
        self.assertNotIn("orchid-93", self.supplied_context())
        self.say("tell me more about that")
        self.assertIn("orchid-93", self.supplied_context())
        self.app.forget_session("mochi-local", "session-alpha")
        self.say("tell me more about that")
        self.assertNotIn("orchid-93", self.supplied_context())

    def test_document_replacement_invalidates_cached_passages(self):
        documents.add(self.app, "calibration.txt", b"The zephyr calibration phrase is orchid-93.")
        self.say("What is the zephyr calibration phrase?")
        self.assertIn("orchid-93", self.supplied_context())
        documents.add(self.app, "calibration.txt", b"The zephyr calibration phrase is amber-42.")
        self.say("tell me more about that")
        self.assertNotIn("orchid-93", self.supplied_context())
        self.say("What is the zephyr calibration phrase?")
        self.assertIn("amber-42", self.supplied_context())

    def test_pack_provenance_and_narration_stay_in_conversation(self):
        packs.install(self.app, pack())
        self.say("How do bees find flowers?")
        self.assertIn("Bees dance", self.supplied_context())
        self.assertIn("didn't look anything up", self.say("Where did that come from?", "session-bravo"))
        self.assertIn("Bee Book", self.say("Where did that come from?"))
        self.assertIn("Part one", self.say("Tell me about Bee Book"))
        self.assertIn("No knowledge pack", self.say("next part", "session-bravo"))
        self.assertIn("Part two", self.say("next part"))
        self.say("forget our conversation")
        self.assertIn("No knowledge pack", self.say("next part"))
        self.assertIn("didn't look anything up", self.say("Where did that come from?"))

    def test_removed_pack_cannot_provide_old_source(self):
        packs.install(self.app, pack())
        self.say("How do bees find flowers?")
        self.assertIn("Bee Book", self.say("Where did that come from?"))
        self.assertIn("Removed Bee Book", self.say("remove pack bee book", "session-bravo"))
        self.assertIn("didn't look anything up", self.say("Where did that come from?"))

    def test_no_session_direct_search_never_retains_reference(self):
        documents.add(self.app, "calibration.txt", b"The zephyr calibration phrase is orchid-93.")
        self.assertIn("orchid-93", "\n".join(brain.teachings(self.app, "mochi-local", "zephyr calibration")))
        self.assertNotIn("orchid-93", "\n".join(brain.teachings(self.app, "mochi-local", "tell me more about that")))
        self.assertIsNone(self.app.session_references("mochi-local", "unknown-session"))


if __name__ == "__main__":
    unittest.main()
