"""Rehabilitation must keep its evidence valid during iterative repairs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.core import LessonLedger
from mochi.rehab_pipeline import RehabilitationPipeline
from mochi.rehab_workspace import RehabilitationWorkspace, _event, _tree_digest, _bounded_process
from mochi.rehabilitation import RehabilitationManager, matching_stability, restricted_report_binding, canonical, digest
from mochi.rehab_workspace import TEST_RUNNER, MAX_OUTPUT


class IterativeRehabTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = self.root / "source"
        source.mkdir()
        (source / "agent.py").write_text("value = 1\n", encoding="utf-8")
        manager = RehabilitationManager(self.root / "cases.json")
        self.case = manager.open_case("test-agent", source="test")
        self.cid = self.case["case_id"]
        manager.transition(self.cid, "rehabilitation", operator_authorized=True, evidence="operator review")
        self.lab = RehabilitationWorkspace(self.root / "labs")
        self.pipeline = RehabilitationPipeline(manager, self.lab, LessonLedger(self.root / "lessons.json"))
        self.wid = self.pipeline.stage(source, self.cid, operator_authorized=True)["workspace"]["workspace_id"]

    def test_after_failed_validation_next_repair_invalidates_old_report(self):
        # Record synthetic evidence, not a real run of candidate code.
        manifest, folder = self.lab._load(self.wid)
        result = {"passed": False, "candidate_tree_sha256": _tree_digest(manifest["files"]),
                  "error": "synthetic_failure", "approved_repair_ids": []}
        manifest["validation"] = result
        _event(manifest, "candidate_validation_completed", result)
        self.lab._save(manifest, folder)
        proposed = self.pipeline.propose_repair(self.wid, "agent.py", "value = 2\n",
                                                description="reviewed change", operator_authorized=True)
        self.assertIsNone(self.lab._load(self.wid)[0]["validation"])
        edit = proposed["workspace_repair"]
        self.pipeline.approve_repair(self.wid, edit["repair_id"],
                                     approval_reason="reviewed", operator_authorized=True)
        self.assertIsNone(self.lab._load(self.wid)[0]["validation"])

    def test_unrecorded_files_are_not_silently_ignored_in_candidate(self):
        _, folder = self.lab._load(self.wid)
        (folder / "candidate" / ".env").write_text("test", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unrecorded files"):
            self.lab._load(self.wid)

    def test_empty_smoke_suite_does_not_pass(self):
        import subprocess
        import sys
        from mochi.rehab_workspace import TEST_RUNNER, MAX_OUTPUT
        with tempfile.TemporaryDirectory() as directory:
            code = TEST_RUNNER.replace("/workspace", directory.replace("\\", "/"))
            result = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_validation_preflight_failure_recovers_case_state(self):
        with patch.object(self.lab, "validate_docker", side_effect=ValueError("preflight")):
            with self.assertRaisesRegex(ValueError, "preflight"):
                self.pipeline.validate(self.wid, operator_authorized=True)
        self.assertEqual(self.pipeline.manager.list_cases()[0]["state"], "rehabilitation")

    def _report(self, number, *, passed=True, candidate="c"*64, **changes):
        report = {
            "workspace_id": self.wid, "candidate_tree_sha256": candidate,
            "runner": "docker_disposable_container", "image": "python:3.12.8-slim",
            "image_id": "sha256:" + "a"*64, "image_pull_policy": "never",
            "network": "disabled", "candidate_mount": "read_only", "container_root": "read_only",
            "capabilities": "dropped_all", "no_new_privileges": True, "pids_limit": 64,
            "memory_limit": "512m", "cpu_limit": 1, "timeout_seconds": 30,
            "test_runner_sha256": digest(TEST_RUNNER), "approved_repair_ids": [],
            "passed": passed, "returncode": 0 if passed else 1,
            "error": None if passed else "synthetic_failure", "output_sha256": digest(f"mock output {number}"),
            "output_capture": "bounded_merged_binary", "output_limit_bytes": MAX_OUTPUT,
            "container_logging": "disabled", "cleanup_status": "confirmed_absent",
            "client_stopped": True, "output_overflow": False, "captured_output_bytes": 15,
            "captured_output_sha256": digest(f"mock output {number}"),
            "container_name": "mochi-rehab-" + f"{number:024x}",
        }
        report.update(changes)
        return {**report, "evidence_sha256": digest(canonical(report))}

    def _assessment(self, reports):
        return {"workspace_id": self.wid, "candidate_tree_sha256": "c"*64,
                "stable": True, "required_rounds": len(reports), "completed_rounds": len(reports),
                "runs": [{"round": i, "candidate_tree_sha256": "c"*64, "passed": True,
                          "evidence_sha256": report["evidence_sha256"]}
                         for i, report in enumerate(reports, 1)]}

    @staticmethod
    def _artifact(report, kind="restricted_test_evidence"):
        return {"artifact_type": kind, "payload": report}

    def test_stability_binding_rejects_mixed_duplicate_or_missing_evidence(self):
        from copy import deepcopy
        first, second = self._report(1), self._report(2)
        hash1, hash2, candidate = first["evidence_sha256"], second["evidence_sha256"], "c"*64
        summary = self._assessment([first, second])
        case = {"artifacts": [self._artifact(first), self._artifact(second),
                              self._artifact(summary, "stability_assessment")]}
        self.assertIsNotNone(matching_stability(case, self.wid, candidate, hash2))
        self.assertIsNone(matching_stability(case, self.wid, candidate, hash1))
        self.assertIsNone(matching_stability(case, "lab-aaaaaaaaaaaa", candidate, hash2))
        for change in ("duplicate", "mixed", "missing", "config", "digest", "forged_runner"):
            bad = deepcopy(case)
            if change == "duplicate":
                bad["artifacts"][-1]["payload"]["runs"][1]["evidence_sha256"] = hash1
            elif change == "mixed":
                bad["artifacts"][-1]["payload"]["runs"][0]["candidate_tree_sha256"] = "d"*64
            elif change == "missing":
                bad["artifacts"].pop(0)
            elif change == "digest":
                bad["artifacts"][0]["payload"]["output_sha256"] = "f"*64
            else:
                changed = self._report(1, **({"runner": "synthetic"} if change == "forged_runner"
                                  else {"image_id": "sha256:" + "e"*64}))
                bad["artifacts"][0]["payload"] = changed
                bad["artifacts"][-1]["payload"]["runs"][0]["evidence_sha256"] = changed["evidence_sha256"]
            with self.subTest(change=change):
                self.assertIsNone(matching_stability(bad, self.wid, candidate, hash2))

    def test_restricted_report_requires_exact_configuration_and_current_digest(self):
        self.assertIsNotNone(restricted_report_binding(self._report(1)))
        for change in (
            {"runner": "arbitrary"}, {"image_id": None}, {"network": "enabled"},
            {"container_root": "writable"}, {"no_new_privileges": 1},
            {"test_runner_sha256": "f"*64}, {"returncode": False}, {"passed": "yes"},
            {"timeout_seconds": 0}, {"approved_repair_ids": ["invalid"]},
            {"output_sha256": "not a hash"}, {"output_capture": "unbounded"},
            {"output_overflow": True}, {"cleanup_status": "unconfirmed_stop_required"},
            {"container_logging": "enabled"}, {"client_stopped": False},
            {"output_limit_bytes": MAX_OUTPUT + 1}, {"captured_output_bytes": MAX_OUTPUT + 1},
            {"container_name": "--force"}, {"captured_output_sha256": "invalid"},
        ):
            with self.subTest(change=change):
                self.assertIsNone(restricted_report_binding(self._report(1, **change)))

    def test_stability_cannot_cherry_pick_around_a_failure_or_new_repair(self):
        first, second = self._report(1), self._report(3)
        final_hash = second["evidence_sha256"]
        boundary_cases = [
            self._artifact(self._report(2, passed=False)),
            self._artifact({"workspace_id": self.wid}, "repair_proposed"),
            self._artifact({"workspace_id": self.wid}, "validation_preflight_failure"),
            self._artifact({"workspace_id": self.wid, "stable": False}, "stability_assessment"),
        ]
        for inserted in boundary_cases:
            case = {"artifacts": [self._artifact(first), inserted, self._artifact(second),
                                 self._artifact(self._assessment([first, second]), "stability_assessment")]}
            with self.subTest(kind=inserted["artifact_type"]):
                self.assertIsNone(matching_stability(case, self.wid, "c"*64, final_hash))
        valid = {"artifacts": [self._artifact(first), self._artifact(second),
                              self._artifact(self._assessment([first, second]), "stability_assessment")]}
        valid["artifacts"].append(self._artifact(self._report(4, passed=False)))
        self.assertIsNone(matching_stability(valid, self.wid, "c"*64, final_hash))

    def test_lower_ledger_rejects_skipped_failed_outcome_and_requires_new_attempts(self):
        manager = self.pipeline.manager
        first, failed, second = self._report(1), self._report(2, passed=False), self._report(3)
        for report in (first, failed, second):
            manager.transition(self.cid, "validation", operator_authorized=True, evidence="Mocked test fixture.")
            # Deliberately omit the failed artifact: the independent ledger
            # outcome order must still reject selecting only earlier passes.
            if report["passed"]:
                manager.record_artifact(self.cid, "restricted_test_evidence", report, operator_authorized=True)
            manager.record_validation(self.cid, isolated_workspace_attested=True, tests_passed=report["passed"],
                evidence="Synthetic fixture outcome.", evidence_sha256=report["evidence_sha256"],
                candidate_sha256="c"*64, workspace_id=self.wid, isolation_basis="test fixture", operator_authorized=True)
            if report is not second:
                manager.transition(self.cid, "rehabilitation", operator_authorized=True, evidence="Next mock round.")
        manager.record_artifact(self.cid, "stability_assessment", self._assessment([first, second]), operator_authorized=True)
        with self.assertRaisesRegex(PermissionError, "consecutive"):
            manager.transition(self.cid, "reintegrated", operator_authorized=True, evidence="Cherry-picked passes.")
        for number in (4, 5):
            manager.transition(self.cid, "rehabilitation", operator_authorized=True, evidence="Fresh mock round.")
            manager.transition(self.cid, "validation", operator_authorized=True, evidence="Start mock round.")
            report = self._report(number)
            if number == 4:
                fresh_first = report
            manager.record_artifact(self.cid, "restricted_test_evidence", report, operator_authorized=True)
            manager.record_validation(self.cid, isolated_workspace_attested=True, tests_passed=True,
                evidence="Fresh fixture outcome.", evidence_sha256=report["evidence_sha256"],
                candidate_sha256="c"*64, workspace_id=self.wid, isolation_basis="test fixture", operator_authorized=True)
        manager.record_artifact(self.cid, "stability_assessment", self._assessment([fresh_first, report]), operator_authorized=True)
        restored = manager.transition(self.cid, "reintegrated", operator_authorized=True, evidence="Consecutive reviewed fixture.")
        self.assertEqual(restored["state"], "reintegrated")

    def test_artifact_payload_and_sequence_are_bound_to_audit(self):
        import json
        manager = self.pipeline.manager
        manager.record_artifact(self.cid, "note", {"value": "original"}, operator_authorized=True)
        pristine = manager.path.read_text(encoding="utf-8")
        for change in ("recompute_payload_hash", "reorder", "delete"):
            data = json.loads(pristine)
            artifacts = data["cases"][0]["artifacts"]
            if change == "recompute_payload_hash":
                artifacts[-1]["payload"]["value"] = "changed"
                artifacts[-1]["payload_sha256"] = digest(canonical(artifacts[-1]["payload"]))
            elif change == "reorder":
                artifacts.reverse()
            else:
                artifacts.pop()
            manager.path.write_text(json.dumps(data), encoding="utf-8")
            self.assertFalse(manager.verify_audit()["valid"])
            with self.assertRaises(ValueError):
                manager.record_artifact(self.cid, "note", {"value": "new"}, operator_authorized=True)
            manager.path.write_text(pristine, encoding="utf-8")
        self.assertTrue(manager.verify_audit()["valid"])

    def test_unpinned_image_does_not_execute_and_case_recovers(self):
        with patch("mochi.rehab_workspace._bounded_process",
                   return_value={"returncode": 1, "output": b"image missing", "error": None,
                                 "overflow": False, "client_stopped": True}) as call:
            with self.assertRaisesRegex(ValueError, "pinned local Docker image"):
                self.pipeline.validate(self.wid, operator_authorized=True)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[0][:3], ["docker", "image", "inspect"])
        case = self.pipeline.manager.list_cases()[0]
        self.assertEqual(case["state"], "rehabilitation")
        self.assertEqual(case["artifacts"][-1]["artifact_type"], "validation_preflight_failure")

    @staticmethod
    def _process(output=b"", code=0, error=None, overflow=False, stopped=True):
        return {"output": output, "returncode": code, "error": error,
                "overflow": overflow, "client_stopped": stopped}

    def test_real_benign_host_pipe_is_bounded_on_output_and_timeout(self):
        import sys
        # These are fixed trusted fixture subprocesses, never candidate code.
        success = _bounded_process([sys.executable, "-c", "print('ok')"], timeout=3, limit=1024)
        self.assertEqual(success["returncode"], 0)
        self.assertEqual(success["output"].strip(), b"ok")
        self.assertIsNone(success["error"])
        exact = _bounded_process([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x'*1024)"],
                                 timeout=3, limit=1024)
        self.assertFalse(exact["overflow"])
        self.assertEqual(len(exact["output"]), 1024)
        flood = _bounded_process([sys.executable, "-c",
                                 "import sys; sys.stderr.buffer.write(b'x'*1048576);sys.stderr.flush()"],
                                timeout=3, limit=1024)
        self.assertTrue(flood["overflow"])
        self.assertEqual(flood["error"], "output_limit_exceeded")
        self.assertEqual(len(flood["output"]), 1024)
        self.assertTrue(flood["client_stopped"])
        stalled = _bounded_process([sys.executable, "-u", "-c", "import time; print('partial');time.sleep(10)"],
                                   timeout=0.2, limit=1024)
        self.assertEqual(stalled["error"], "timeout")
        self.assertIn(b"partial", stalled["output"])
        self.assertTrue(stalled["client_stopped"])

    def test_normal_restricted_run_confirmed_absent_and_bound_in_audit(self):
        import json
        calls = []
        def docker(command, **kwargs):
            calls.append(command)
            if command[1:3] == ["image", "inspect"]:
                return self._process(("sha256:" + "a"*64).encode())
            if command[1] == "run":
                self.assertIn("--log-driver", command)
                self.assertEqual(command[command.index("--log-driver")+1], "none")
                self.assertIn("--network", command)
                self.assertEqual(command[command.index("--network")+1], "none")
                return self._process(b"one mock test passed")
            if command[1] == "ps":
                return self._process()
            self.fail("unexpected Docker operation")
        with patch("mochi.rehab_workspace._bounded_process", side_effect=docker):
            response = self.pipeline.validate(self.wid, operator_authorized=True)
        report = response["report"]
        self.assertTrue(report["passed"])
        self.assertEqual(report["cleanup_status"], "confirmed_absent")
        self.assertIsNotNone(restricted_report_binding(response["case_artifact"]["payload"]))
        self.assertEqual(len(calls), 3)
        manifest, folder = self.lab._load(self.wid)
        self.assertFalse((folder / "validation.lock").exists())
        # Bound both output and cleanup to completion, even if caller modifies digest.
        data = json.loads((folder / "workspace.json").read_text())
        data["validation"]["cleanup_status"] = "unconfirmed_stop_required"
        (folder / "workspace.json").write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "bounded validation report"):
            self.lab._load(self.wid)

    def test_output_overflow_stops_stability_with_bounded_evidence(self):
        calls = []
        def docker(command, **kwargs):
            calls.append(command)
            if command[1:3] == ["image", "inspect"]:
                return self._process(("sha256:" + "a"*64).encode())
            if command[1] == "run":
                return self._process(b"\xff"*MAX_OUTPUT, -9, "output_limit_exceeded", True)
            if command[1] in ("rm", "ps"):
                return self._process()
            self.fail("unexpected Docker operation")
        with patch("mochi.rehab_workspace._bounded_process", side_effect=docker):
            summary = self.pipeline.validate_stability(self.wid, operator_authorized=True, rounds=3)
        self.assertFalse(summary["stability"]["stable"])
        self.assertEqual(summary["stability"]["completed_rounds"], 1)
        self.assertEqual(sum(c[1]=="run" for c in calls), 1)
        run_name = calls[1][calls[1].index("--name")+1]
        self.assertEqual(calls[2], ["docker", "rm", "-f", run_name])
        self.assertIn(f"name=^/{run_name}$", calls[3])
        manifest, folder = self.lab._load(self.wid)
        report = manifest["validation"]
        self.assertEqual(report["error"], "output_limit_exceeded")
        self.assertTrue(report["output_overflow"])
        self.assertLessEqual(len(report["output"].encode()), MAX_OUTPUT)
        self.assertEqual(report["captured_output_bytes"], MAX_OUTPUT)
        self.assertEqual(report["captured_output_sha256"], __import__("hashlib").sha256(b"\xff"*MAX_OUTPUT).hexdigest())
        self.assertFalse((folder / "validation.lock").exists())
        self.assertEqual(self.pipeline.manager.list_cases()[0]["state"], "rehabilitation")

    def test_unconfirmed_cleanup_blocks_retry_even_after_repair_approval(self):
        calls = []
        def docker(command, **kwargs):
            calls.append(command)
            if command[1:3] == ["image", "inspect"]:
                return self._process(("sha256:" + "a"*64).encode())
            if command[1] == "run":
                return self._process(b"partial", -9, "timeout")
            if command[1] == "rm":
                return self._process(b"daemon unreachable", 1)
            if command[1] == "ps":
                return self._process(b"daemon unreachable", 1)
            self.fail("unexpected Docker operation")
        with patch("mochi.rehab_workspace._bounded_process", side_effect=docker):
            report = self.pipeline.validate(self.wid, operator_authorized=True)["report"]
            self.assertFalse(report["passed"])
            self.assertEqual(report["cleanup_status"], "unconfirmed_stop_required")
            count = len(calls)
            with self.assertRaisesRegex(PermissionError, "cleanup is unconfirmed"):
                self.pipeline.validate(self.wid, operator_authorized=True)
            self.assertEqual(len(calls), count)
        manifest, folder = self.lab._load(self.wid)
        self.assertTrue((folder / "validation.lock").exists())
        self.assertEqual(report["container_name"], (folder / "validation.lock").read_text())
        self.assertEqual(self.pipeline.manager.list_cases()[0]["state"], "rehabilitation")
        edit = self.pipeline.propose_repair(self.wid, "agent.py", "value = 2\n", description="review", operator_authorized=True)
        self.pipeline.approve_repair(self.wid, edit["workspace_repair"]["repair_id"], approval_reason="review", operator_authorized=True)
        with patch("mochi.rehab_workspace._bounded_process") as call:
            with self.assertRaisesRegex(PermissionError, "cleanup is unconfirmed"):
                self.pipeline.validate(self.wid, operator_authorized=True)
            call.assert_not_called()

    def test_interrupted_start_blocks_further_validation(self):
        manifest, folder = self.lab._load(self.wid)
        _event(manifest, "candidate_validation_started", {"container_name": "mochi-rehab-" + "a"*24})
        self.lab._save(manifest, folder)
        with patch("mochi.rehab_workspace._bounded_process") as call:
            with self.assertRaisesRegex(PermissionError, "cleanup is unconfirmed"):
                self.pipeline.validate(self.wid, operator_authorized=True)
            call.assert_not_called()

    def test_string_authorization_or_pass_status_is_not_approval(self):
        manager = self.pipeline.manager
        with self.assertRaises(PermissionError):
            manager.transition(self.cid, "validation", operator_authorized="yes", evidence="not authorized")
        manager.transition(self.cid, "validation", operator_authorized=True, evidence="Mocked test")
        with self.assertRaises(TypeError):
            manager.record_validation(self.cid, isolated_workspace_attested=True, tests_passed="false",
                evidence="Invalid result", evidence_sha256="a"*64, candidate_sha256="c"*64,
                workspace_id=self.wid, isolation_basis="mock", operator_authorized=True)

    def test_direct_ledger_reintegration_requires_current_stability(self):
        manager=self.pipeline.manager
        manager.transition(self.cid,"validation",operator_authorized=True,evidence="test")
        manager.record_validation(self.cid,isolated_workspace_attested=True,tests_passed=True,
            evidence="single synthetic pass",evidence_sha256="a"*64,candidate_sha256="b"*64,
            workspace_id=self.wid,isolation_basis="synthetic",operator_authorized=True)
        with self.assertRaisesRegex(PermissionError,"repeated"):
            manager.transition(self.cid,"reintegrated",operator_authorized=True,evidence="attempt")
        self.assertEqual(manager.list_cases()[0]["state"],"validation")

    def test_oversized_diff_and_noop_do_not_modify_candidate(self):
        for text in ("value = 1\n", "x = '" + "a" * 100_001 + "'\n"):
            with self.assertRaisesRegex(ValueError, "diff limit"):
                self.pipeline.propose_repair(self.wid, "agent.py", text,
                                             description="test", operator_authorized=True)
        manifest, folder = self.lab._load(self.wid)
        self.assertEqual(manifest["repairs"], [])
        self.assertEqual((folder / "candidate" / "agent.py").read_text(encoding="utf-8"), "value = 1\n")


if __name__ == "__main__":
    unittest.main()
