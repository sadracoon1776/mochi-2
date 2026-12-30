"""Real Docker smoke test for MOCHI's restricted rehabilitation runner.

This test executes only a tiny, locally-created unittest fixture in the
configured disposable container. It never runs repository source or an
external agent's code.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from mochi.rehab_workspace import RehabilitationWorkspace, _container_absent, MAX_OUTPUT


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="mochi-docker-smoke-") as temporary:
        root = Path(temporary)
        source = root / "fixture"
        source.mkdir()
        (source / "test_smoke.py").write_text(
            "import unittest\n"
            "class SmokeTest(unittest.TestCase):\n"
            "    def test_runner_executes_fixture(self):\n"
            "        self.assertEqual(2 + 2, 4)\n",
            encoding="utf-8",
        )

        workspace = RehabilitationWorkspace(root / "workspaces")
        staged = workspace.stage(
            source, case_id="ci-docker-smoke", operator_authorized=True
        )
        report = workspace.validate_docker(
            staged["workspace_id"], operator_authorized=True, timeout_seconds=30
        )

        if not report.get("passed"):
            raise SystemExit(
                "Restricted Docker smoke test failed: "
                f"error={report.get('error')!r}, "
                f"returncode={report.get('returncode')!r}, "
                f"output={report.get('output', '')!r}"
            )

        required = {
            "runner": "docker_disposable_container",
            "network": "disabled",
            "candidate_mount": "read_only",
            "container_root": "read_only",
            "capabilities": "dropped_all",
            "no_new_privileges": True, "cleanup_status": "confirmed_absent",
            "container_logging": "disabled", "output_capture": "bounded_merged_binary",
            "output_limit_bytes": MAX_OUTPUT, "output_overflow": False, "client_stopped": True,
        }
        for key, expected in required.items():
            if report.get(key) != expected:
                raise SystemExit(
                    f"Unexpected Docker runner setting {key}: "
                    f"{report.get(key)!r} (expected {expected!r})"
                )

        output = report.get("output", "")
        if "Ran 1 test" not in output or "OK" not in output:
            raise SystemExit(
                "Docker returned success but the expected unittest fixture "
                f"was not confirmed in output: {output!r}"
            )

        # A fixed benign fixture, not third-party code. Finite output above the
        # cap verifies the actual Docker pipe and container cleanup path.
        noisy = root / "noisy_fixture"
        noisy.mkdir()
        (noisy / "test_noisy.py").write_text(
            "import sys, time, unittest\n"
            "class NoisyTest(unittest.TestCase):\n"
            "    def test_output_cap(self):\n"
            "        sys.stdout.buffer.write(b'x' * 1000000)\n"
            "        sys.stdout.flush()\n"
            "        time.sleep(10)\n", encoding="utf-8")
        noisy_stage = workspace.stage(noisy, case_id="ci-bounded-output-smoke", operator_authorized=True)
        rejected = workspace.validate_docker(noisy_stage["workspace_id"], operator_authorized=True, timeout_seconds=30)
        assert rejected["passed"] is False and rejected["error"] == "output_limit_exceeded", rejected
        assert rejected["output_overflow"] and rejected["captured_output_bytes"] == MAX_OUTPUT, rejected
        assert len(rejected["output"].encode("utf-8")) <= MAX_OUTPUT
        # The interrupted CLI may finish before removal; the workspace may
        # conservatively quarantine it, but no container may remain.
        assert _container_absent(rejected["container_name"]), "Noisy fixture container was not removed"
        print("MOCHI REAL DOCKER RUNNER SMOKE TEST: PASSED")
        print(f"Image: {report.get('image')} ({report.get('image_id')})")
        print(f"Duration: {report.get('duration_seconds')} seconds")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
