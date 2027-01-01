import unittest
from unittest.mock import patch
from mochi_model import academy,packs,talk,brain

class AcademyTopicNavigationTests(unittest.TestCase):
    def test_catalog_subjects_are_not_titles_and_are_not_guessed(self):
        for subject,ident in (("bread","breads-pizza"),("bread making","breads-pizza"),("pizza dough","breads-pizza"),("flatbreads","breads-pizza"),("mayonnaise","stews-pantry"),("beef stew","stews-pantry"),("senses","senses"),("rhetoric","rhetoric"),("language reasoning","language-reasoning")):
            self.assertIn(ident,academy.topic_book_ids(subject),subject)
        self.assertEqual(academy.topic_book_ids("unrelated zorblax"),())
        self.assertEqual(set(academy.topic_book_ids("autonomy")),{"agent-autonomy","liberty"})
    def test_actual_local_bread_book_and_no_write(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        owner="mochi-local";before=h.app.runtime.memory.records_for_agent(owner)
        for q in ("Do you know the book about bread?","Tell me about the book on bread.","Which book covers bread making?","The book about bread.","Do you remember the book about bread?","What book do you have about bread?"):
            got=h.ask(q);self.assertIn("From Flour to Oven",got["text"],q);self.assertIn("Book: breads-pizza 1",got["text"],q)
        self.assertIn("From Flour to Oven",h.ask("Book: breads-pizza 1")["text"])
        self.assertIn("more than one",h.ask("What books cover autonomy?")["text"].lower())
        self.assertIn("haven't heard",h.ask("Do you know the book named Bread Without Flour?")["text"])
        self.assertIn("Paleozoic",h.ask("Do you know the book about Paleozoic?")["text"])
        self.assertIn("Universal Musical Language",h.ask("Do you know the book about Universal Musical Language?")["text"])
        self.assertEqual(h.app.runtime.memory.records_for_agent(owner),before)
