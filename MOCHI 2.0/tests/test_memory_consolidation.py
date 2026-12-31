"""Owner-scoped, reversible memory compilation and retrieval."""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi import consolidation, links, retrieval
from mochi.application import MochiApplication
from mochi.core import MemoryStore, atomic_json_write
from mochi.governance import Registry
from mochi_model import brain, memory, panel, talk
from run import build_runtime


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = MemoryStore(Path(folder.name) / "memory.json")
        self.owner = "mochi-local"

    def add(self, content, **kwargs):
        return self.store.remember(content, category=kwargs.pop("category", "note"),
                                   agent_id=kwargs.pop("agent_id", self.owner), **kwargs)

    def test_rule_groups_preserve_distinct_words_and_id_across_restart(self):
        self.add("I like coffee.")
        self.add("I enjoy coffee.")
        self.add("Coffee is something I like.")
        raw = self.store.export_archive(agent_id=self.owner)
        groups = consolidation.compile_owned(self.store, self.owner)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].variant_count, 3)
        self.assertEqual({r["content"] for r in groups[0].records}, {r["content"] for r in raw})
        reloaded = MemoryStore(self.store.path)
        self.assertEqual(consolidation.compile_owned(reloaded, self.owner)[0].concept_id, groups[0].concept_id)
        self.assertEqual(reloaded.export_archive(agent_id=self.owner), raw)

    def test_distinct_polarities_qualifiers_values_and_categories_not_grouped(self):
        for text in ("I like coffee", "I dislike coffee", "I don't like coffee",
                     "I enjoy coffee sometimes", "I enjoy tea", "My favorite color is blue",
                     "my favorite color is green", "I like coffee without milk"):
            self.add(text)
        self.add("I like coffee", category="approved_suggestion")
        groups = consolidation.compile_owned(self.store, self.owner)
        self.assertEqual(len(groups), 9)
        self.assertFalse(consolidation.compatible(groups[0].representative, groups[2].representative))

    def test_open_question_does_not_become_assertion(self):
        self.add("I like coffee?")
        self.add("I enjoy coffee")
        self.assertEqual(len(consolidation.compile_owned(self.store, self.owner)), 2)

    def test_negative_contraction_group_but_not_opposite(self):
        self.add("I don't like coffee")
        self.add("I do not like coffee")
        self.add("I enjoy coffee")
        groups = consolidation.compile_owned(self.store, self.owner)
        self.assertEqual(sorted(c.variant_count for c in groups), [1,2])

    def test_trust_owner_and_hidden_filter(self):
        self.add("I like tea")
        self.add("I enjoy tea", trust="untrusted")
        self.add("I enjoy tea", agent_id="another")
        self.add("I enjoy tea", category="superseded")
        groups = consolidation.compile_owned(self.store, self.owner)
        self.assertEqual(len(groups), 2)
        self.assertEqual(sum(c.variant_count for c in groups), 2)
        self.assertTrue(all(r["agent_id"] == self.owner for c in groups for r in c.records))

    def test_lesson_equivalent_questions_same_answer_only(self):
        self.add("Define: gleam = A small light.", category="lesson")
        self.add("What does gleam mean? = A small light.", category="lesson")
        self.add("What is the definition of gleam? = A loud crash.", category="lesson")
        groups = consolidation.compile_owned(self.store, self.owner)
        self.assertEqual(sorted(c.variant_count for c in groups), [1,2])

    def test_rank_one_slot_for_concept_and_keeps_other_notes(self):
        for text in ("I like coffee", "I enjoy coffee", "Coffee is something I like", "Coffee machine needs cleaning", "Coffee beans stored in cupboard"):
            self.add(text)
        ranked = consolidation.ranked(self.store, self.owner, "coffee")
        self.assertEqual(len(ranked), 3)
        text = "\n".join(retrieval.context(self.store, self.owner, "coffee"))
        self.assertIn("3 wordings, not independent proof", text)
        self.assertIn("machine needs cleaning", text)
        self.assertIn("stored in cupboard", text)

    def test_manual_equivalence_review_retirement_and_stale_link(self):
        a = self.add("The garden fence is made of wood")
        b = self.add("The wooden garden fence")
        prop = links.add(self.store, self.owner, a["memory_id"], b["memory_id"],
                         "equivalent_to", by="owner", why="Same fence note")
        registry = Registry(self.store)
        self.assertEqual(len(consolidation.compile_owned(self.store,self.owner)), 2)
        self.assertIsNone(links.add(self.store,self.owner,b["memory_id"],a["memory_id"],
            "equivalent_to",by="owner",why="Same pair"))
        registry.set_status(self.owner, prop["id"], "approved")
        self.assertEqual(len(consolidation.compile_owned(self.store,self.owner)), 1)
        registry.set_status(self.owner, prop["id"], "retired")
        self.assertEqual(len(consolidation.compile_owned(self.store,self.owner)), 2)
        self.assertEqual(len(self.store.records_for_agent(self.owner)),2)
        self.store.forget(a["memory_id"],agent_id=self.owner)
        self.assertEqual(len(consolidation.compile_owned(self.store,self.owner)),1)

    def test_approved_alias_is_bound_to_exact_wording(self):
        a = self.add("The fence is wooden")
        b = self.add("The garden fence is made of wood")
        prop = links.add(self.store, self.owner, a["memory_id"], b["memory_id"], "equivalent_to",
                         by="owner", why="Same fence")
        Registry(self.store).set_status(self.owner, prop["id"], "approved")
        self.assertEqual(len(consolidation.compile_owned(self.store, self.owner)), 1)
        self.store.update(b["memory_id"], agent_id=self.owner, content="The garden gate is made of metal")
        self.assertEqual(len(consolidation.compile_owned(self.store, self.owner)), 2)
        self.assertEqual(links.active(self.store, self.owner), [])
        fresh = links.add(self.store, self.owner, a["memory_id"], b["memory_id"], "equivalent_to",
                          by="owner", why="Review changed wording")
        self.assertIsNotNone(fresh)

    def test_manual_incompatible_and_untrusted_links_rejected(self):
        a = self.add("The garden fence has 3 boards")
        b = self.add("The garden fence has 4 boards")
        c = self.add("The garden fence has 3 boards",trust="untrusted")
        for bad in (b,c):
            with self.assertRaises(ValueError):
                links.add(self.store,self.owner,a["memory_id"],bad["memory_id"],
                    "equivalent_to",by="owner",why="potential link")
        self.assertEqual(len(Registry(self.store).items(self.owner)),0)

    def test_candidates_read_only_until_explicit_proposal(self):
        a = self.add("The jade telescope lens is stored in the wooden case")
        b = self.add("The wooden case stores the jade telescope lens")
        pairs = consolidation.candidates(self.store,self.owner)
        self.assertEqual(len(pairs),1)
        self.assertEqual({r["memory_id"] for r in pairs[0]},{a["memory_id"],b["memory_id"]})
        self.assertEqual(len(Registry(self.store).items(self.owner)),0)
        self.assertEqual(len(consolidation.compile_owned(self.store,self.owner)),2)

    def test_forgotten_variant_does_not_reappear_and_group_shrinks(self):
        a = self.add("I like tea")
        b = self.add("I enjoy tea")
        before = consolidation.compile_owned(self.store,self.owner)[0]
        retrieval.erase(self.store,a["memory_id"],self.owner)
        after = consolidation.compile_owned(self.store,self.owner)[0]
        self.assertEqual(after.variant_count,1)
        self.assertEqual(after.concept_id,before.concept_id)
        self.assertEqual(after.representative["memory_id"],b["memory_id"])


class LiveHostTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.owner = "mochi-local"
        env = patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        env.start(); self.addCleanup(env.stop)
        self.net = patch.object(brain,"_call",side_effect=AssertionError("No network"))
        self.net.start(); self.addCleanup(self.net.stop)
        self.app = MochiApplication(build_runtime(Path(self.temp.name)))
        class NoAnswer:
            def generate(self, **kw): return talk.UNKNOWN
        self.app.connect_agent(agent_id=self.owner, identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(NoAnswer()), consent=True, operator_authorized=True,
            declared_capabilities=["text_generation"])
        talk.STATES.clear()

    def say(self, prompt): return talk.respond(self.app,self.owner,prompt,session_id="compile-test")["text"]
    def command(self, prompt): return panel.handle(self.app,self.owner,prompt)

    def test_exact_duplicate_and_variant_saved_and_compiled(self):
        self.assertIn("remember",self.say("Remember I like coffee"))
        self.assertIn("already have",self.say("Remember I LIKE   COFFEE."))
        self.assertIn("remember",self.say("Remember I enjoy coffee"))
        self.assertIn("remember",self.say("Remember Coffee is something I like"))
        self.assertIn("3 current local records → 1 concept(s)",self.command("Memory compile"))
        self.assertIn("3 wordings, not independent proof",self.say("Recall: coffee"))
        self.assertIn("I enjoy coffee",self.say("What do you remember?"))

    def test_recall_slots_origin_and_last_alias_removed_on_restart(self):
        for text in ("I like dark coffee", "I enjoy dark coffee", "Dark coffee is something I like",
                     "My preferred time for coffee is after lunch"):
            self.say("Remember " + text)
        self.app.remember(self.owner,"I dislike dark coffee",category="note")  # preexisting conflict
        self.say("Remember I LIKE DARK COFFEE.")
        self.app.runtime.memory.remember("Dark coffee belongs to another owner", category="note", agent_id="other")
        groups = consolidation.compile_owned(self.app.runtime.memory, self.owner)
        group = next(c for c in groups if c.variant_count == 3)
        self.assertEqual(group.source_labels, ["chat_command"])
        reply = self.say("Recall: coffee")
        self.assertIn("3 wordings, not independent proof", reply)
        self.assertIn("after lunch", reply)
        self.assertIn("dislike dark coffee", reply)
        self.assertNotIn("another owner", reply)
        # Original list is stable; remove the first three notes individually.
        for remaining in (2, 1, 0):
            self.assertIn("I forgot", self.say("Forget note 1"))
            groups = consolidation.compile_owned(self.app.runtime.memory, self.owner)
            self.assertEqual(sum(c.variant_count for c in groups if c.concept_id == group.concept_id), remaining)
        restarted = MochiApplication(build_runtime(Path(self.temp.name)))
        from mochi_model import offline_reasoning
        reply = offline_reasoning.answer(restarted, self.owner, "coffee")
        self.assertIn("after lunch", reply)
        self.assertIn("dislike dark coffee", reply)
        self.assertNotIn("wordings, not independent proof", reply)
        self.assertNotIn("I enjoy dark coffee", reply)
        self.assertNotIn("I like dark coffee", reply)

    def test_duplicate_detection_beyond_1000_previous_notes(self):
        store = self.app.runtime.memory
        memory.save(self.app,self.owner,"I like coffee")
        oldest = memory.notes(self.app,self.owner)[0]
        bulk = [dict(oldest,memory_id=f"mem-{n:012x}",content=f"unique filler note {n}") for n in range(1100)]
        atomic_json_write(store.path,[oldest,*bulk])
        self.assertIsNone(memory.save(self.app,self.owner,"I like coffee."))
        self.assertEqual(len(memory.notes(self.app,self.owner)),1101)

    def test_exact_lesson_repeat_not_resaved_and_variants_preserved(self):
        self.assertIn("learned",self.say("Teach: Define gleam = A small light."))
        self.assertIn("already have",self.say("Teach: Define gleam = A small light."))
        self.assertIn("learned",self.say("Teach: What does gleam mean = A small light."))
        groups = consolidation.compile_owned(self.app.runtime.memory,self.owner)
        self.assertEqual(len([c for c in groups if c.variant_count==2]),1)

    def test_owner_review_and_unlink_through_panel(self):
        self.say("Remember The jade telescope lens is stored in the wooden case")
        self.say("Remember The wooden case stores the jade telescope lens")
        self.assertIn("similarity only",self.command("Memory candidates"))
        self.assertIn("Queued 1",self.command("Memory propose"))
        review=self.command("Review")
        code=re.search(r"^- ([a-f0-9]{12}): Link:",review,re.M).group(1)
        self.assertIn("Approved",self.command("approve review "+code))
        self.assertIn("2 current local records → 1 concept(s)",self.command("Memory compile"))
        self.assertIn("Retired",self.command("Memory unlink "+code))
        self.assertIn("2 current local records → 2 concept(s)",self.command("Memory compile"))

    def test_strict_consent_and_other_owner_compiler_gate(self):
        self.assertIn("authorized local owner session",panel.handle(self.app,"other","Memory compile"))
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertIn("cannot bypass strict memory consent",self.command("Memory compile"))


if __name__ == "__main__":
    unittest.main()


class ConditionalStorageRecallTests(unittest.TestCase):
    def test_exact_context_preserves_source_and_never_promotes_current_location(self):
        from mochi_model import server
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}), patch.object(server,"build_runtime",lambda:build_runtime(Path(tmp))):
            app=server.build_application()
            talk.STATES.clear()
            owner=server.AGENT_ID
            def ask(q):
                return talk.respond(app,owner,q,session_id="context-storage-001")["text"]
            for note in ("At work, I keep my ruler in the drawer.",
                         "At home, I store my ruler on the shelf.",
                         "On weekends, I store my ruler in the pouch."):
                self.assertIn("remember",ask("Remember: "+note).lower())
            store=app.runtime.memory
            store.remember("At work, I keep my ruler in the trunk.",category="note",agent_id="other")
            store.remember("At work, I keep my ruler in the suitcase.",category="note",agent_id=owner,trust="untrusted")
            before=store.export_archive(agent_id=owner)
            app=server.build_application()
            for question,included,excluded in (
                ("Where do I keep my ruler at work?","drawer",("shelf","pouch","trunk","suitcase")),
                ("At home, where do I store my ruler?","shelf",("drawer","pouch")),
                ("Where do I keep my ruler on weekends?","pouch",("drawer","shelf")),
                ("Where do I keep my ruler at school?","don't have",("drawer","shelf","pouch")),
                ("Where do I keep my ruler today?","can't verify",("drawer","shelf","pouch")),
                ("Where do I keep my ruler?","Which situation",("drawer","shelf","pouch")),
            ):
                with self.subTest(question=question):
                    reply=ask(question)
                    self.assertIn(included,reply)
                    for value in excluded:self.assertNotIn(value,reply)
            self.assertEqual(before,app.runtime.memory.export_archive(agent_id=owner))
            self.assertIn("remember",ask("Remember: At work, I keep my ruler in the locker.").lower())
            reply=ask("Where do I keep my ruler at work?")
            self.assertIn("won't choose",reply);self.assertIn("drawer",reply);self.assertIn("locker",reply);self.assertNotIn("shelf",reply)

    def test_context_variants_never_merge_across_scope_or_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=MemoryStore(Path(tmp)/"memory.json")
            rows=[]
            for note in ("At work, I keep my ruler in the drawer.",
                         "At work, I store my ruler in the drawer.",
                         "At home, I keep my ruler in the drawer.",
                         "At work, I keep my ruler on the shelf.",
                         "I keep my ruler in the drawer."):
                rows.append(store.remember(note,category="note",agent_id="mochi-local"))
            self.assertEqual(sorted(c.variant_count for c in consolidation.compile_owned(store,"mochi-local")),[1,1,1,2])
            for other in rows[2:]:
                self.assertFalse(consolidation.compatible(rows[0],other))
            self.assertTrue(consolidation.compatible(rows[0],rows[1]))
            self.assertEqual(consolidation.question_signature("Where do I keep my ruler at work?"),("stored-at-scope","at work","my ruler"))
            for text in ("At work, I might keep my ruler in a drawer.",
                         "At work, I keep my ruler in the drawer today.",
                         "At home, I keep my ruler in the drawer and the cupboard.",
                         "At work, I keep my ruler in the drawer?"):
                self.assertIsNone(consolidation.scoped_storage_note(text))
