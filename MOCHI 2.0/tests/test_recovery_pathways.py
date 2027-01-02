"""Existing immune and rehabilitation interfaces compose advisory strategies.
All positive/negative faults are synthetic fixtures, not actual repairs.
"""
import itertools
import unittest
from unittest.mock import patch,Mock
from mochi.rehabilitation import host_recovery_path, validation_recovery_path, describe_recovery_path
from mochi.rehab_workspace import compact_validation_diagnostics
from mochi_model import rehab_panel, talk
import test_interface as interface_fixture


class RecoveryTests(unittest.TestCase):
    def test_host_fault_matrix_no_duplicate_or_unknown_retry(self):
        keys=("memory_control_guard_collision","memory_write_not_saved","memory_write_unverified")
        for values in itertools.product((0,3),repeat=3):
            for calibration in (False,True):
                counts=dict(zip(keys,values))
                path=host_recovery_path(counts,calibration)
                self.assertEqual(len(set(path)),len(path))
                if values[2]:
                    self.assertEqual(path[0],"check_saved_outcome")
                    self.assertNotIn("verify_write",path)
                elif values[1]:
                    self.assertIn("verify_write",path)
                    self.assertLess(path.index("check_saved_outcome"),path.index("verify_write"))
                else:
                    self.assertNotIn("check_storage",path)
                self.assertEqual("verify_guard" in path,bool(values[0] or not calibration))
                if values==(0,0,0) and calibration:self.assertEqual(path,())
        self.assertEqual(host_recovery_path({},True),("stop_isolation",))
        self.assertEqual(host_recovery_path(dict.fromkeys(keys,False),True),("stop_isolation",))

    def report(self,output="",**changes):
        report={"passed":False,"candidate_tree_sha256":"a"*64,"cleanup_status":"confirmed_absent",
                "client_stopped":True,"output":output,"output_overflow":False,"error":"regression_tests_failed"}
        report.update(changes)
        return report

    def route(self,report,status=None):
        return validation_recovery_path(compact_validation_diagnostics(report),
            {"suspended":False,"remaining":2} if status is None else status,report)

    def test_code_diagnostics_mix_without_repeated_checks(self):
        r=self.report("Traceback (most recent call last):\nImportError: private secret\nFAIL: fixture\nAssertionError: fixture\nTimeoutError: fixture\nMemoryError: fixture\nPermissionError: fixture\nSyntaxError: fixture")
        effects=self.route(r)
        self.assertEqual(effects,("preserve_candidate","check_syntax","check_dependency","check_boundary",
                                  "check_budget","check_assertion","review_change","verify_candidate"))
        self.assertNotIn("private secret",describe_recovery_path(effects))
        self.assertEqual(self.route(self.report("AssertionError: fixture\n"*100)),
                         ("preserve_candidate","check_assertion","review_change","verify_candidate"))
        self.assertEqual(self.route(self.report("unstructured output")),("preserve_candidate","check_capture"))
        self.assertEqual(self.route(self.report("unknown",error="timeout")),
                         ("preserve_candidate","check_budget","review_change","verify_candidate"))

    def test_code_hard_gates_precede_any_printed_output(self):
        r=self.report("FAIL: assertion")
        for status in ({"suspended":True,"remaining":2},{"suspended":False,"remaining":0},
                       {"suspended":False,"remaining":9},{"suspended":False,"remaining":True},{}):
            self.assertEqual(self.route(r,status),("stop_isolation",))
        for mutation in ({"cleanup_status":"unconfirmed_stop_required"},{"client_stopped":False},
                         {"error":"candidate_changed_during_test"},{"candidate_tree_sha256":None}):
            self.assertEqual(self.route(self.report("FAIL: assertion",**mutation)),("stop_isolation",))
        for mutation in ({"output_overflow":True},{"error":"output_capture_failed"},{"error":"output_limit_exceeded"},{"passed":None}):
            self.assertEqual(self.route(self.report("FAIL: assertion",**mutation)),("preserve_candidate","check_capture"))
        self.assertEqual(self.route(self.report("FAIL: printed by candidate",passed=True,error=None)),())
        self.assertEqual(self.route(self.report("OK",passed=True,error="regression_tests_failed")),("stop_isolation",))
        pressured=self.route(r,{"suspended":False,"remaining":1})
        self.assertEqual(pressured[-2:],("last_attempt_review","verify_candidate"))
        self.assertNotIn("review_change",pressured)
        self.assertEqual(self.route(r,{"suspended":True,"remaining":0}),("stop_isolation",))

    def test_fresh_marker_composition_matrix(self):
        # Compare independently authored marker→effect expectations across
        # every subset (512) of the nine known diagnostic marker classes.
        examples=(("Traceback (most recent call last):","check_assertion"),
                  ("FAIL: sample","check_assertion"),("ERROR: sample","check_assertion"),
                  ("SyntaxError: sample","check_syntax"),("ImportError: sample","check_dependency"),
                  ("AssertionError: sample","check_assertion"),("PermissionError: sample","check_boundary"),
                  ("TimeoutError: sample","check_budget"),("MemoryError: sample","check_budget"))
        checked=0
        for mask in range(1<<len(examples)):
            chosen=[row for i,row in enumerate(examples) if mask&(1<<i)]
            path=self.route(self.report("\n".join(row[0] for row in chosen)))
            if not chosen:
                self.assertEqual(path,("preserve_candidate","check_capture"))
            else:
                self.assertEqual(set(path[1:-2]),{row[1] for row in chosen})
                self.assertEqual(path[-2:],("review_change","verify_candidate"))
                self.assertEqual(len(set(path)),len(path))
            checked+=1
        self.assertEqual(checked,512)

    def test_actual_http_host_self_check_and_code_projection(self):
        h=interface_fixture.InterfaceTests("test_lab_self_check_is_private_read_only_and_owner_scoped")
        h.setUp();self.addCleanup(h.doCleanups)
        c=h.application.runtime.telemetry
        for kind in ("memory_write_not_saved","memory_write_unverified","memory_control_guard_collision"):
            c.record_internal_fault("mochi-local",kind)
        bank=h.application.runtime.memory.records_for_agent("mochi-local")
        r=h.post("/chat",{"prompt":"Lab self-check","session_id":"immune-test-session"})
        self.assertIn("Recovery pathway (advisory; not executed)",r["text"])
        self.assertIn("Do not create a duplicate",r["text"])
        self.assertIn("Keep the credential guard unchanged",r["text"])
        self.assertNotIn("request one authorized retry",r["text"])
        self.assertTrue(r["private_turn"])
        self.assertEqual(bank,h.application.runtime.memory.records_for_agent("mochi-local"))
        lab=Mock()
        report=self.report("ImportError: synthetic secret never display\nAssertionError: fixture\nFAIL: fixture")
        lab.workspace._load.return_value=({"case_id":"case-fixture","validation":report},None)
        lab.manager.repair_attempt_status.return_value={"suspended":False,"remaining":2,"failed_runs":1,"limit":3}
        with patch.object(rehab_panel,"_pipeline",return_value=lab):
            r=h.post("/panel",{"prompt":"Lab diagnostics lab-0123456789ab","session_id":"immune-test-session"})
            self.assertIn("Compare missing imports",r["text"])
            self.assertIn("Case failure pressure: 1/3",r["text"])
            self.assertEqual(r["text"].count("Reproduce the smallest failing behavior"),1)
            self.assertNotIn("synthetic secret",r["text"])
            lab.manager.repair_attempt_status.return_value={"suspended":True,"remaining":0}
            stopped=h.post("/panel",{"prompt":"Lab diagnostics lab-0123456789ab","session_id":"immune-test-session"})
            self.assertIn("Stop recovery here",stopped["text"])
            self.assertNotIn("Compare missing imports",stopped["text"])
            self.assertNotIn("Use the existing restricted validation gate",stopped["text"])
        self.assertFalse(lab.validate.called)
        self.assertFalse(lab.propose_repair.called)
