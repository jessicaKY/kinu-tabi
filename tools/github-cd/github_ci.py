"""Read-only GitHub CI preflight; never a production deployment authorization.

Only GET requests to the fixed KINU TABI repository. No checkout, workflow
execution, secret retrieval, billing call, rerun, push or deployment.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess

REPO = "jessicaKY/kinu-tabi"
REPO_ID = 1410039264
BRANCH = "ci/independent-services-20261030"
WORKFLOW = ".github/workflows/ci.yml"
JOBS = {"changes", "ci-policy", "frontend-ci", "backend-ci", "mcp-ci", "ci-gate"}
CONTROL_ROOTS = (".github/", "tools/ci/")


class Rejected(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def sha(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def positive(value):
    return type(value) is int and value > 0


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def load_policy(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate policy key")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=pairs)


def validate_policy(policy):
    require(type(policy) is dict and set(policy) == {
        "schemaVersion", "purpose", "repository", "repositoryId", "baselineCommit",
        "controlRoots", "controlFiles"}, "Unexpected policy schema")
    require(type(policy["schemaVersion"]) is int and policy["schemaVersion"] == 1 and
            policy["purpose"] == "review-only" and policy["repository"] == REPO and
            type(policy["repositoryId"]) is int and policy["repositoryId"] == REPO_ID and
            sha(policy["baselineCommit"]) and policy["controlRoots"] == list(CONTROL_ROOTS), "Invalid policy identity")
    files = policy["controlFiles"]
    require(type(files) is dict and WORKFLOW in files and len(files) >= 2, "Missing control file policy")
    for path, entry in files.items():
        require(path.startswith(CONTROL_ROOTS) and type(entry) is dict and
                set(entry) == {"mode", "type", "sha"} and entry["mode"] in {"100644", "100755"} and
                entry["type"] == "blob" and sha(entry["sha"]), "Invalid control file policy entry")


def get_api(endpoint):
    # A fixed host, fixed repo and fixed GET-only endpoint allowlist, even for library callers.
    suffix = endpoint.removeprefix(f"repos/{REPO}/")
    patterns = (r"actions/runs/[1-9][0-9]{0,19}",
                r"actions/runs/[1-9][0-9]{0,19}/attempts/[1-9][0-9]{0,9}/jobs\?per_page=100",
                r"git/commits/[0-9a-f]{40}", r"git/trees/[0-9a-f]{40}\?recursive=1")
    require(endpoint.startswith(f"repos/{REPO}/") and any(re.fullmatch(p, suffix) for p in patterns),
            "Endpoint outside read-only allowlist")
    process = subprocess.run(["gh", "api", "--hostname", "github.com", "--method", "GET",
                              "-H", "Accept: application/vnd.github+json", endpoint],
                             capture_output=True, text=True, timeout=30, check=False)
    require(process.returncode == 0, "GitHub GET failed; check network/authentication (response not logged)")
    try:
        return json.loads(process.stdout)
    except (ValueError, RecursionError) as exc:
        raise Rejected("Invalid GitHub JSON") from exc


def validate_run(run, candidate, run_id, attempt):
    require(type(run) is dict, "Invalid run response")
    for key, expected in {"id": run_id, "run_attempt": attempt, "head_sha": candidate,
                          "path": WORKFLOW, "head_branch": BRANCH, "event": "push",
                          "status": "completed", "conclusion": "success"}.items():
        actual = run.get(key)
        require(type(actual) is type(expected) and actual == expected, "Run mismatch: " + key)
    for key in ("repository", "head_repository"):
        repo = run.get(key)
        require(type(repo) is dict and repo.get("full_name") == REPO and
                type(repo.get("id")) is int and repo["id"] == REPO_ID, "Run repository/fork mismatch")
    return {key: run[key] for key in ("id", "run_attempt", "head_sha", "path", "head_branch", "event", "status", "conclusion")}


def validate_jobs(response, candidate, run_id, attempt=1, required_services=()):
    require(type(required_services) in (tuple, list) and all(
        type(service) is str and service in ('frontend', 'backend', 'mcp')
        for service in required_services), 'Unknown required service')
    mandatory = {'changes', 'ci-policy', 'ci-gate'} | {s + '-ci' for s in required_services}
    require(type(response) is dict and type(response.get("total_count")) is int and
            response["total_count"] == 6 and type(response.get("jobs")) is list and
            len(response["jobs"]) == 6, "Incomplete jobs response; pagination or count mismatch")
    jobs = response["jobs"]
    require(all(type(j) is dict and type(j.get("name")) is str for j in jobs), "Invalid job")
    require({j["name"] for j in jobs} == JOBS and len({j.get("id") for j in jobs}) == 6,
            "Missing/duplicate/unexpected job")
    for job in jobs:
        require(positive(job.get("id")) and type(job.get("run_id")) is int and job["run_id"] == run_id and
                type(job.get("run_attempt")) is int and job['run_attempt'] == attempt and
                job.get("head_sha") == candidate and job.get("status") == "completed" and
                job.get("conclusion") in ({'success'} if job['name'] in mandatory else {'success', 'skipped'}),
                "Job did not satisfy the required CI result for the exact candidate/attempt")
    return [{k: job[k] for k in ("id", "name", "run_id", "head_sha", "status", "conclusion")}
            for job in sorted(jobs, key=lambda j: j["name"])]


def validate_tree(tree, tree_sha, policy):
    require(type(tree) is dict and tree.get("sha") == tree_sha and tree.get("truncated") is False and
            type(tree.get("tree")) is list, "Invalid or truncated Git tree")
    files = {}
    seen = set()
    for entry in tree["tree"]:
        require(type(entry) is dict and type(entry.get("path")) is str, "Invalid tree entry")
        path = entry["path"]
        require(path not in seen, "Duplicate tree path")
        seen.add(path)
        if path.startswith(CONTROL_ROOTS) and entry.get("type") != "tree":
            files[path] = {key: entry.get(key) for key in ("mode", "type", "sha")}
    require(files == policy["controlFiles"], "CI control files changed; independent policy review required")
    return files


def collect(policy, candidate, run_id, attempt, api=get_api, required_services=()):
    validate_policy(policy)
    require(sha(candidate) and positive(run_id) and positive(attempt), "Invalid SHA/run/attempt")
    path = f"repos/{REPO}/actions/runs/{run_id}"
    run = validate_run(api(path), candidate, run_id, attempt)
    jobs = validate_jobs(api(f"{path}/attempts/{attempt}/jobs?per_page=100"), candidate, run_id,
                         attempt, required_services)
    commit = api(f"repos/{REPO}/git/commits/{candidate}")
    require(type(commit) is dict and commit.get("sha") == candidate and type(commit.get("tree")) is dict and
            sha(commit["tree"].get("sha")), "Commit/tree mismatch")
    tree_sha = commit["tree"]["sha"]
    files = validate_tree(api(f"repos/{REPO}/git/trees/{tree_sha}?recursive=1"), tree_sha, policy)
    # Only this exact, trusted CI gate can attest that a skipped product was
    # unselected. Never return passed before its full control policy is matched;
    # preserve skipped in the evidence rather than claiming fresh test success.
    # Detect a rerun or status change while collecting the evidence.
    require(validate_run(api(path), candidate, run_id, attempt) == run, "Run changed during collection")
    return {"schemaVersion": 1, "mode": "github-readonly-preflight", "passed": True,
            "productionAuthorized": False, "checkedAtUTC": datetime.now(timezone.utc).isoformat(),
            "repository": REPO, "repositoryId": REPO_ID, "sourceCommit": candidate,
            "run": run, "jobs": jobs, "treeSha": tree_sha, "controlFilesMatched": len(files),
            "policyDigest": hashlib.sha256(canonical(policy)).hexdigest(),
            "ciMetadataVerified": True, "trustedPolicyInstalled": False,
            "limits": ["Policy and verifier are still writable by the development account",
                       "No independent test-quality or full transitive dependency attestation",
                       "No artifact, environment, live deployment, human approval or release lock grant",
                       "Snapshot only; revalidate within the future publication transaction"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--run", required=True, type=int)
    parser.add_argument("--attempt", required=True, type=int)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        require(not Path(args.output).exists(), "Refusing to overwrite evidence")
        result = collect(load_policy(args.policy), args.sha, args.run, args.attempt)
        with Path(args.output).open("x") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
        print(json.dumps({k: result[k] for k in ("passed", "productionAuthorized", "sourceCommit", "controlFilesMatched")}))
    except (Rejected, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(json.dumps({"passed": False, "productionAuthorized": False, "error": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
