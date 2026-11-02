import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "release-evidence"))
from review import JOBS, REPO, evidence


class ReleaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.run = {"id": 123, "run_attempt": 1, "repository": {"full_name": REPO},
                    "head_repository": {"full_name": REPO}, "path": ".github/workflows/ci.yml",
                    "head_sha": self.sha, "event": "push", "head_branch": "ci/independent-services-20261030",
                    "status": "completed", "conclusion": "success"}
        self.jobs = [{"name": n, "conclusion": "success", "run_id": 123, "head_sha": self.sha} for n in JOBS]

    def review(self, run=None, jobs=None):
        return evidence("react", self.sha, "b" * 64, self.run if run is None else run,
                        self.jobs if jobs is None else jobs)

    def test_review_does_not_authorize_release(self):
        self.assertFalse(self.review()["productionAuthorized"])

    def test_reject_other_candidate_fork_or_workflow(self):
        for overrides in [{"head_sha": "c"*40}, {"head_repository": {"full_name": "other/kinu-tabi"}},
                          {"path": ".github/workflows/other.yml"}, {"event": "pull_request"}]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.review(run={**self.run, **overrides})

    def test_reject_incomplete_or_mismatched_jobs(self):
        for jobs in [self.jobs[:-1], [dict(j, run_id=124) for j in self.jobs],
                     [dict(self.jobs[0], conclusion="skipped"), *self.jobs[1:]]]:
            with self.assertRaises(ValueError):
                self.review(jobs=jobs)
