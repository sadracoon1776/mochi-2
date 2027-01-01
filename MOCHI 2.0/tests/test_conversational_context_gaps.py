"""Fresh, bounded paraphrase families after scorecard diagnostics (not a new holdout)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import academy, brain, dictionary, memory, talk
from run import build_runtime


class NoAnswer:
    def generate(self,**kwargs):return talk.UNKNOWN


PREFERENCES=(
    "What can you recall that I enjoy?",
    "What do you recall I like?",
    "What have I told you that I enjoy?",
    "What have I said I like?",
    "What things have I told you I enjoy?",
    "What do you remember about what I enjoy?",
    "Well, what can you remember that I enjoy?",
    "Hey Mochi, what do you recall I enjoy?",
)
DEFINITIONS=(
    ("What do you mean by deduction?","deduction"),
    ("What do you mean by 'hypothesis'?","hypothesis"),
    ("What do you mean by the word corroboration?","corroboration"),
    ("What did you mean by inference?","inference"),
    ("Please tell me what you mean by analogy.","analogy"),
    ("What do you mean by glacier?","glacier"),
    ("Could you explain what you mean by coherence?","coherence"),
)


class ConversationalContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        p=patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        p.start();self.addCleanup(p.stop)
        provider=patch.object(brain,"_call",side_effect=AssertionError("No provider allowed"))
        provider.start();self.addCleanup(provider.stop)
        self.addCleanup(talk.STATES.clear)
        self.start()

    def start(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(NoAnswer()),consent=True,operator_authorized=True,
            declared_capabilities=["text_generation"])

    def ask(self,q,session="context-gap-test"):
        return talk.respond(self.app,"mochi-local",q,session_id=session)

    def test_preferences_use_current_owner_records_after_restart(self):
        self.ask("I like roasted hazelnuts.")
        self.ask("I dislike licorice.")
        self.app.runtime.memory.remember("I like plum jam.",agent_id="different-owner",category="note",trust="local")
        self.start()
        original=memory.notes(self.app,"mochi-local")
        for i,q in enumerate((*PREFERENCES,"What do I enjoy?","Do you remember what I like?")):
            with self.subTest(q=q):
                reply=self.ask(q,session=f"preference-context-{i:02}")
                self.assertIn("roasted hazelnuts",reply["text"])
                self.assertNotIn("plum jam",reply["text"])
                self.assertNotIn("You told me you like: licorice",reply["text"])
                self.assertEqual(original,memory.notes(self.app,"mochi-local"))

    def test_preference_query_negative_controls(self):
        for q in (
            "What can you recall that she enjoys?",
            "What did I tell you about what I dislike?",
            "What have I said I like or hate?",
            "What do you remember about what I enjoy and save it?",
            'She asked "what have I said I like?"',
            "What have I said I might like?",
            "What do you remember that I used to like?",
            "Pretend I asked what you remember I like.",
            "What do you remember about what I enjoy if I were a fox?",
        ):
            with self.subTest(q=q):
                self.assertFalse(memory.likes_query(q))
                self.assertIsNone(memory.owner_recall_surface(q))

    def test_conversational_definitions_route_bounded_references(self):
        before=self.app.runtime.memory.records_for_agent("mochi-local")
        for i,(q,term) in enumerate(DEFINITIONS):
            with self.subTest(q=q):
                self.assertEqual(dictionary.lexical_intent(q),("define",term))
                reply=self.ask(q,session=f"definition-context-{i:02}")
                self.assertIn(term,reply["text"].lower())
                self.assertTrue(dictionary.SOURCE in reply["text"] or "Academy" in reply["text"],reply)
                self.assertEqual(before,self.app.runtime.memory.records_for_agent("mochi-local"))

    def test_unbound_context_and_unrelated_requests_not_dictionary(self):
        for q in ("What do you mean by that?","What do you mean by my house?","What did you mean by it?",
                  'She said "what do you mean by quartz?"',"What do you mean by open the door and run?",
                  "What do you mean by zzyyzziqqqq?"):
            with self.subTest(q=q):
                self.assertIsNone(dictionary.handle(q))
        for q in ("What do you mean by my house?","What do you mean by that?",
                  "What do you mean by inference and save it?"):
            self.assertIsNone(academy.definition_subject(q))


if __name__=="__main__":unittest.main()
