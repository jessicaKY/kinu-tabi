"""Verify run provenance. The proposed digest still needs artifact and approval verification."""
import json
import os
from pathlib import Path
import re
import subprocess

REPO = "jessicaKY/kinu-tabi"
SERVICES = {"react", "mcp", "fastapi", "hold-expiry", "payment-reconcile", "lifecycle-worker", "try-on-worker"}
JOBS = {"changes", "ci-policy", "frontend-ci", "backend-ci", "mcp-ci", "ci-gate"}


def evidence(service, sha, digest, run, jobs):
    if service not in SERVICES or not re.fullmatch("[0-9a-f]{40}", sha) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid service, source SHA or artifact digest")
    if not (run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO
            and run["path"] == ".github/workflows/ci.yml" and run["head_sha"] == sha
            and run["event"] == "push" and run["head_branch"] in {"deploy/react-20261023", "ci/independent-services-20261030"}
            and run["status"] == "completed" and run["conclusion"] == "success"):
        raise ValueError("CI evidence does not match the candidate")
    if (len(jobs) != len(JOBS) or {j["name"] for j in jobs} != JOBS or
            any(j["conclusion"] != "success" or j["head_sha"] != sha or j["run_id"] != run["id"] for j in jobs)):
        raise ValueError("All six jobs must pass for this source commit")
    return {"service": service, "sourceSha": sha, "proposedArtifactSha256": digest,
            "ciRun": run["id"], "ciAttempt": run["run_attempt"], "productionAuthorized": False}


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], text=True))


def main():
    run_id = os.environ["CI_RUN_ID"]
    if not re.fullmatch("[1-9][0-9]{0,19}", run_id):
        raise ValueError("Invalid run ID")
    path = f"repos/{REPO}/actions/runs/{run_id}"
    run = api(path)
    jobs = api(f"{path}/attempts/{int(run['run_attempt'])}/jobs?per_page=100")
    if str(run["id"]) != run_id or jobs["total_count"] != len(jobs["jobs"]):
        raise ValueError("Incomplete CI evidence")
    record = evidence(os.environ["SERVICE"], os.environ["SOURCE_SHA"], os.environ["ARTIFACT_SHA256"], run, jobs["jobs"])
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write("### Release candidate review\n\n```json\n" + json.dumps(record, indent=2) + "\n```\n")


if __name__ == "__main__":
    main()
