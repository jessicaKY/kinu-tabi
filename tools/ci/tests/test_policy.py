import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CI = Path(__file__).resolve().parents[1]
ROOT = CI.parents[1]
sys.path.insert(0, str(CI))
from changes import classify, selection
from gate import failures
from run_python import clean_environment

class SelectionTests(unittest.TestCase):
    def test_independent_and_shared_paths(self):
        self.assertEqual(classify(["react/src/page.tsx"]), dict(frontend=True, backend=False, mcp=False))
        self.assertEqual(classify(["mcp-preview/production_server.py"]), dict(frontend=False, backend=False, mcp=True))
        self.assertEqual(classify(["backend/app/orders.py"]), dict(frontend=False, backend=True, mcp=True))
        self.assertTrue(all(classify([".github/workflows/ci.yml"]).values()))
        self.assertTrue(all(classify(["unexpected/new-file"]).values()))
        self.assertFalse(any(classify(["docs/ci.md"]).values()))
    def test_booking_contract_selects_its_backend_check(self):
        for name in ("booking_schema.py", "booking-openapi.json"):
            self.assertEqual(classify(["tools/contracts/" + name]), dict(frontend=False, backend=True, mcp=False))

    def test_missing_base_manual_and_empty_select_all(self):
        for name, event in [("workflow_dispatch", {}), ("push", {"before": "0" * 40}), ("pull_request", {})]:
            self.assertTrue(all(selection(name, event).values()))
        self.assertTrue(all(classify([]).values()))
    def test_deleted_and_renamed_paths_are_not_lost(self):
        with patch("changes.subprocess.check_output", return_value=b"backend/old.py\0react/new.ts\0") as command:
            self.assertTrue(all(selection("push", {"before": "a"*40}).values()))
            self.assertIn("--no-renames", command.call_args.args[0])
    def test_missing_git_object_is_conservative(self):
        with patch("changes.subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "git")):
            self.assertTrue(all(selection("push", {"before": "a"*40}).values()))

class GateTests(unittest.TestCase):
    def valid(self):
        return {"changes": {"result": "success", "outputs": dict(frontend="true", backend="true", mcp="false")},
                "ci-policy": {"result": "success"}, "frontend-ci": {"result": "success"},
                "backend-ci": {"result": "success"}, "mcp-ci": {"result": "skipped"}}
    def test_expected_skip_only(self):
        self.assertEqual(failures(self.valid()), [])
        for result in ("failure", "cancelled", "skipped", None):
            data = self.valid(); data["backend-ci"]["result"] = result
            self.assertTrue(failures(data), result)
    def test_missing_outputs_or_failed_selection_is_not_green(self):
        data = self.valid(); data["changes"]["outputs"].pop("mcp")
        self.assertTrue(failures(data))
        data = self.valid(); data["changes"]["result"] = "failure"
        self.assertTrue(failures(data))
        data = self.valid(); data.pop("ci-policy")
        self.assertTrue(failures(data))
    def test_cancelled_unselected_job_is_not_green(self):
        data = self.valid(); data["mcp-ci"]["result"] = "cancelled"
        self.assertTrue(failures(data))

class IsolationTests(unittest.TestCase):
    def test_host_credentials_do_not_reach_tests(self):
        with patch.dict("os.environ", {"AWS_ACCESS_KEY_ID":"fixture", "GOOGLE_APPLICATION_CREDENTIALS":"private.json", "TAPPAY_PARTNER_KEY":"fixture", "DATABASE_URL":"production", "RUN_3DS_INTEGRATION":"true", "PYTHONPATH":"unsafe"}):
            env = clean_environment("/tmp/empty-ci-home")
        for name in ("AWS_ACCESS_KEY_ID", "GOOGLE_APPLICATION_CREDENTIALS", "TAPPAY_PARTNER_KEY", "PYTHONPATH"):
            self.assertNotIn(name, env)
        self.assertEqual(env["RUN_3DS_INTEGRATION"], "false")
        self.assertIn("127.0.0.1:1", env["DATABASE_URL"])
    def test_every_python_test_is_reviewed(self):
        policy = json.loads((CI / "test-policy.json").read_text())
        for service, folder in [("backend", "backend/tests"), ("mcp", "mcp-preview")]:
            found = {p.name for p in (ROOT/folder).glob("test_*.py")}
            self.assertEqual(found, set(policy[service]["include"]) | set(policy[service]["deferred"]))
    def test_dependency_locks_match_reviewed_inputs(self):
        manifest = json.loads((CI / "lock-inputs.json").read_text())
        for relative, digest in manifest.items():
            self.assertEqual(hashlib.sha256((ROOT/relative).read_bytes()).hexdigest(), digest, relative)

if __name__ == "__main__":
    unittest.main()
