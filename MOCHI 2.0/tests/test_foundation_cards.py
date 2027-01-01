"""Single canonical Academy companion, exact scoped read-only retrieval."""
import hashlib
import io
import importlib.util
import zipfile
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import academy, reference_preflight as references, packs
import test_reviewed_chat_reasoning as fixture
import update

class FoundationArtifactsTests(unittest.TestCase):
    def test_all_exact_questions_and_aliases_have_single_source(self):
        info, by_key, by_id = academy._foundations()
        self.assertEqual(len(by_id), 170)
        self.assertEqual(len(by_key),396)
        self.assertEqual(references.verify_foundations(),75242)
        self.assertEqual(references.verify()[0],45)
        keys={academy._foundation_key(q) for r in academy.lessons()
              for q in (r["question"],*r.get("aliases",()))}
        self.assertFalse(keys.intersection(by_key))
        self.assertNotIn("http", (academy.ROOT/"foundations.json").read_text(encoding="utf-8").lower())
        for row in by_id.values():
            for prompt in (row["question"],*row["aliases"]):
                answer=academy.direct_question(prompt)
                self.assertIsInstance(answer,packs.PrivateReference,prompt)
                self.assertEqual(answer,row["answer"],prompt)
                self.assertEqual(answer.display_text,row["answer"])
                self.assertIn(row["id"],answer.source_text)
                self.assertIn(info["sources"][row["source"]],answer.source_text)

    def test_extended_geography_and_source_boundaries(self):
        for q, answer in (
            ("What is Angola's capital city?", "Luanda"),
            ("Name the formal capital of Benin", "Porto-Novo"),
            ("Explain the difference between the ancient wonders and the 2007 voted wonders", "not ranked"),
            ("Explain the different transport roles of xylem and phloem", "source and sink"),
        ):
            reply = academy.foundation_direct(q)
            self.assertIsInstance(reply, packs.PrivateReference)
            self.assertIn(answer, reply.display_text)
            self.assertNotIn("http", reply.display_text)
        for q in (
            "Angola", "What is not Angola's capital city",
            "What is Angola's capital city and my residence",
            "Quote what is Angola's capital city",
            "What is Benin's government seat today", "What is the highest ranked 2007 wonder",
            "Explain xylem in chess", "Which continent am I currently in",
        ):
            self.assertIsNone(academy.foundation_direct(q), q)

    def test_unqualified_and_mixed_prompts_never_use_exact_card(self):
        for prompt in (
            'What is a watershed in this neighbourhood?', 'What is my cell?', 'What is the ion in my drink?',
            'Quote “What is an angle in geometry?”', 'What is not a gene?', 'What is a gene, and where is mine?',
            'What is the oldest existing map?', 'What is the current voltage at home?', 'What is copper in chess?',
            'Remember: What is an integer?', 'What is x? Explain what is a prime number.',
            'What is DNA in a fictional story?'):
            self.assertIsNone(academy.foundation_direct(prompt),prompt)
        for prompt in ('Study: foundations', 'Study: foundations Space','Foundation: F050'):
            self.assertIsInstance(academy.foundation_study(prompt),packs.PrivateReference)
        self.assertIn('No such',academy.foundation_study('Foundation: F999'))
        self.assertIn('No such',academy.foundation_study('Study: foundations Unknown'))

    def test_tamper_cannot_reuse_cached_valid_row(self):
        q='What is a prime number?'
        self.assertIn("integer",academy.foundation_direct(q))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=root/references.FOUNDATIONS_PATH
            data.parent.mkdir(parents=True)
            raw=(academy.ROOT/'foundations.json').read_bytes()
            data.write_bytes(raw)
            manifest=root/references.FOUNDATIONS_MANIFEST
            manifest.write_bytes((academy.ROOT/"foundations-manifest.json").read_bytes())
            with patch.object(academy,'ROOT',data.parent):
                self.assertIn("integer",academy.foundation_direct(q))
                pinned=manifest.read_bytes()
                manifest.write_bytes(pinned.replace(b'"bytes": 75242',b'"bytes": 75241'))
                self.assertIsNone(academy.foundation_direct(q))
                self.assertRaises(ValueError,references.verify_foundations,root)
                manifest.write_bytes(pinned)
                data.write_bytes(raw.replace(b'positive divisors',b'positive numbers ',1))
                self.assertIsNone(academy.foundation_direct(q))
                self.assertIn("cannot verify",academy.foundation_study("Study: foundations"))
                self.assertRaises(ValueError,references.verify_foundations,root)
                data.unlink()
                self.assertIsNone(academy.foundation_direct(q))
                self.assertRaises(ValueError,references.verify_foundations,root)

class FoundationHTTPTests(unittest.TestCase):
    def setUp(self):
        self.host=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.host.setUp();self.addCleanup(self.host.doCleanups)
    def ask(self,p,session='foundation-owner-a'):
        return self.host.ask(p,session=session)
    def test_reference_answer_voice_display_source_and_no_memory_writes(self):
        self.ask('Remember: The sketchpad is on the shelf.')
        bank=self.host.app.runtime.memory.path
        before=(bank.read_bytes(),bank.stat().st_mtime_ns)
        info, keys, rows=academy._foundations()
        # Sample one canonical and alias in every subject. This is a source
        # coverage check, not a held-out intelligence benchmark.
        groups={}
        for r in rows.values():
            groups.setdefault(r["topic"],r)
        for row in groups.values():
            for question in (row["question"],row["aliases"][0]):
                r=self.ask(question)
                self.assertEqual(r["text"],row["answer"],(question,r))
                self.assertEqual(r["display_text"],row["answer"])
                self.assertTrue(r["private_turn"])
                self.assertTrue(r["reference_only"])
                self.assertFalse(r["history_retained"])
                source=self.ask("What is your source?")
                self.assertIn(row["id"],source["text"])
                self.assertIn(info["sources"][row["source"]],source["text"])
        self.assertEqual((bank.read_bytes(),bank.stat().st_mtime_ns),before)
        self.assertEqual(self.host.adapter.calls,0)
        self.assertEqual(list(packs.folder(self.host.app).glob("*.json")),[])
        self.assertNotIn("Foundational",self.ask("What do you remember?")["text"])
    def test_owner_alias_conflicts_remain_unresolved_and_card_unmodified(self):
        # Teach distinct high-confidence owner wordings, intentionally
        # conflicting with one another; this is not world truth.
        q='What is a watershed?'
        alias='What is a drainage basin?'
        self.ask(f'Teach: {q} = A classroom pointer for the owner.')
        one=self.ask(alias)
        self.assertIn('classroom pointer',one['text'])
        self.assertIn('You taught me',one['text'])
        self.ask(f'Teach: {alias} = A different owner explanation.')
        both=self.ask(q)
        self.assertIn('conflicting saved answers',both['text'])
        self.assertIn('conflicting saved answers',self.ask(alias)['text'])
        row=academy._foundations()[1][academy._foundation_key(q)]
        # Explicit source card navigation still returns the pinned original,
        # not the new owner prose.
        card=self.ask('Foundation: '+row['id'])
        self.assertEqual(card['text'],row['answer'])
        self.assertFalse(card['history_retained'])

class FoundationSignedCompanionTests(unittest.TestCase):
    def setup_release(self, root):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
        key=Ed25519PrivateKey.generate()
        (root/update.PUBLIC_KEY_NAME).write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        original={}
        for path in references.FOUNDATIONS_FILES | {references.PREFLIGHT_PATH}:
            original[path]=(references.ROOT/path).read_bytes()
            p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(original[path])
        memory=root/"data/memory.json";memory.parent.mkdir();memory.write_bytes(b"owner synthetic memory")
        changed=json.loads(original[references.FOUNDATIONS_PATH])
        changed["edition"]="1.1"
        changed["cards"][0]["answer"]+=" A place-value column corresponds to a power of ten."
        data=(json.dumps(changed,ensure_ascii=False,indent=2)+"\n").encode()
        pin=(len(data),hashlib.sha256(data).hexdigest())
        manifest=json.loads(original[references.FOUNDATIONS_MANIFEST])
        manifest.update(bytes=pin[0],sha256=pin[1])
        code=original[references.PREFLIGHT_PATH].replace(
            f'FOUNDATIONS_ROW = ({references.FOUNDATIONS_ROW[0]}, "{references.FOUNDATIONS_ROW[1]}")'.encode(),
            f'FOUNDATIONS_ROW = ({pin[0]}, "{pin[1]}")'.encode())
        self.assertNotEqual(code,original[references.PREFLIGHT_PATH])
        next_files={references.PREFLIGHT_PATH:code,references.FOUNDATIONS_PATH:data,
                    references.FOUNDATIONS_MANIFEST:(json.dumps(manifest,indent=2)+"\n").encode()}
        return key,original,next_files,pin

    def signed_zip(self,root,key,files,*,bad_signature=False):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED) as z:
            for name,raw in files.items():
                z.writestr("release/MOCHI 2.0/"+name,raw)
            z.writestr("release/MOCHI 2.0/data/memory.json",b"do not install")
        zipped=buf.getvalue();path=root/"next.zip";path.write_bytes(zipped)
        signature=key.sign(update.signing_message(zipped))
        if bad_signature: signature=bytes([signature[0]^1])+signature[1:]
        Path(str(path)+".sig").write_bytes(signature)
        return path

    def test_signed_future_revisions_and_failure_before_any_changed_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            key, original, next_files, pin=self.setup_release(root)
            baseline={**original,"data/memory.json":(root/"data/memory.json").read_bytes(),
                       update.PUBLIC_KEY_NAME:(root/update.PUBLIC_KEY_NAME).read_bytes()}
            invalid=[]
            for missing in references.FOUNDATIONS_FILES:
                invalid.append({k:v for k,v in next_files.items() if k!=missing})
            invalid += [
                {k:v for k,v in next_files.items() if k!=references.PREFLIGHT_PATH},
                {references.PREFLIGHT_PATH:next_files[references.PREFLIGHT_PATH]},
                {**next_files,references.PREFLIGHT_PATH:original[references.PREFLIGHT_PATH]},
                {**next_files,references.PREFLIGHT_PATH:next_files[references.PREFLIGHT_PATH]+b"\nFOUNDATIONS_ROW = (1, 'bad')\n"},
                {**next_files,references.FOUNDATIONS_PATH:next_files[references.FOUNDATIONS_PATH]+b"tamper"},
                {**next_files,references.FOUNDATIONS_MANIFEST:next_files[references.FOUNDATIONS_MANIFEST].replace(b"foundations.json",b"private.json")},
                {**next_files,references.FOUNDATIONS_MANIFEST:next_files[references.FOUNDATIONS_MANIFEST].replace(b'"bytes":',b'"bytes": 1, "bytes":')},
                {references.FOUNDATIONS_PATH.replace("foundations.json","Foundations.json"):next_files[references.FOUNDATIONS_PATH]},
                {references.PREFLIGHT_PATH.replace("reference_preflight.py","Reference_Preflight.py"):next_files[references.PREFLIGHT_PATH]}
            ]
            with patch.object(update,"HERE",root),patch.object(update,"_download",side_effect=AssertionError("network")):
                for bad in invalid:
                    path=self.signed_zip(root,key,bad)
                    self.assertEqual(update.main(["--archive",str(path),"--yes"]),2)
                    self.assertEqual({name:(root/name).read_bytes() for name in baseline},baseline)
                    self.assertFalse((root/"backups").exists())
                invalid_signature=self.signed_zip(root,key,next_files,bad_signature=True)
                self.assertEqual(update.main(["--archive",str(invalid_signature),"--yes"]),2)
                self.assertEqual({name:(root/name).read_bytes() for name in baseline},baseline)
                path=self.signed_zip(root,key,next_files)
                real=update._atomic_write
                failed=[False]
                def fail_once(target,raw):
                    if target==root/references.FOUNDATIONS_MANIFEST and raw==next_files[references.FOUNDATIONS_MANIFEST] and not failed[0]:
                        failed[0]=True
                        raise OSError("synthetic write failure after code and data replacement")
                    real(target,raw)
                with patch.object(update,"_atomic_write",side_effect=fail_once):
                    self.assertEqual(update.main(["--archive",str(path),"--yes"]),1)
                self.assertTrue(failed[0])
                self.assertEqual({name:(root/name).read_bytes() for name in baseline},baseline)
                from mochi_model.runtime_guard import INCOMPLETE_UPDATE_NAME
                self.assertFalse((root/INCOMPLETE_UPDATE_NAME).exists())
                self.assertEqual(update.main(["--archive",str(path),"--yes"]),0)
                self.assertEqual(update.main(["--archive",str(path),"--yes"]),0)
            for name,expected in next_files.items():
                self.assertEqual((root/name).read_bytes(),expected)
            for name in ("data/memory.json",update.PUBLIC_KEY_NAME):
                self.assertEqual((root/name).read_bytes(),baseline[name])
            # Simulate restart by loading new authored test code from the
            # signed release fixture, never executing remote code here.
            spec=importlib.util.spec_from_file_location("new_foundation_preflight",root/references.PREFLIGHT_PATH)
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            self.assertEqual(module.FOUNDATIONS_ROW,pin)
            self.assertEqual(module.verify_foundations(root),pin[0])
            self.assertRaises(ValueError,references.verify_foundations,root)


if __name__ == '__main__':
    unittest.main()
