# Independent CI

Phase 1A implementation; remote activation and required-check enforcement remain separate gates.
Base: `d86cf60a1063b18cf74d867e331d917269e3098b`. This is the verified Git source. Backend runtime reconciliation remains open: this CI does not certify the current AWS API/workers or reproduce the deployed MCP image.

## Jobs and triggers

For a release, push the whole batch to ci/independent-services-20261030 and wait for Independent CI. The coordinator fast-forwards main to that exact successful SHA. Vercel deploys main to production. The main push does not repeat CI. Keep the release CI branch free of open pull requests to avoid duplicate runs.

`.github/workflows/ci.yml` runs on pull requests, pushes to ci/**, and workflow_dispatch (available after the workflow exists on the default branch). It has read-only contents permission, no deployment environment, no secrets, no OIDC, no artifact upload and no deployment job. Do not push until the activation conditions below are met.

| Job | Work |
|---|---|
| changes | Compare all changed paths with a complete local Git history. Missing base, new branch, manual run or unknown path runs all services. Rename detection is disabled so both old and new paths are included. |
| ci-policy | Test path selection, missing-base fallback, dependency-input fingerprints, test inventory, sanitized environment and failure/cancellation handling. Runs even for documentation-only changes. |
| frontend-ci | Node 24; npm ci from package-lock with install scripts disabled; 23 Vitest files, then existing build script (route-module checks, TypeScript, Vite). |
| backend-ci | Python 3.13; a hash-locked environment; Reviewed unit tests, including fake providers/DB, loopback redirect fixtures, and the four booking POST request contracts from the Phase 2A snapshot. The schema check uses FastAPI in process, inside the existing backend job. |
| mcp-ci | Python 3.13; a separate hash-locked environment; 3 test files (16 tests) with MockTransport/ASGI, including public/member auth and selection isolation. |
| ci-gate | Always runs after all jobs; fails if selection/policy failed, outputs are missing, a selected service failed/cancelled/skipped, or an unselected job unexpectedly failed/cancelled. |

The three service jobs have no dependencies on each other, so one failure does not cancel the others. A newer run on the same PR/ref cancels the obsolete CI run. Each service has a 15-minute limit; changes/policy/gate have 5-minute limits (60 runner-minutes maximum per run). No artifact storage is requested.

Path mapping: react/ → frontend; backend/ → backend + MCP; mcp-preview/ → MCP; docs/, root README/AGENTS → policy only; everything else, including workflow and CI tooling → all. No top-level paths filter can suppress the final check. The future required check is `ci-gate`; it is not enforced until branch protection is actually configured and negative-tested.

## Local use and isolation

Use a clean checkout and Node 24 / Python 3.13. Install backend and MCP locks in different virtual environments:

```sh
python -m pip install --require-hashes -r tools/ci/requirements-backend.lock
python tools/ci/run_python.py backend --check-isolation
python tools/ci/run_python.py backend
# In a separate MCP environment:
python -m pip install --require-hashes -r tools/ci/requirements-mcp.lock
python tools/ci/run_python.py mcp --check-isolation
python tools/ci/run_python.py mcp
python -m unittest discover -s tools/ci/tests -v
python3 tools/ci/run_frontend.py
```

The frontend runner refuses local Vite .env files and shared node_modules symlinks. It installs from the unchanged npm lock, then executes tests/build with a temporary HOME and a minimal environment. The Node tripwire permits only loopback fixture connections. The Python launcher drops host credentials and configuration, points unused origins/DB at port 1, disables optional integration mode, blocks real socket connects/DNS/binds, real DB connections, cloud credential discovery and subprocesses other than the reviewed Node redirect fixture. Test fakes remain functional. In-process ASGI and mocks do not produce external traffic. These are tripwires for trusted tests, not an OS security boundary for hostile code.

No verify_*.py scripts, Docker startup, Alembic migration, production health scripts, application lifespan, real payment, AI generation, SMTP or cloud media are executed. MCP local-service tests can create an ignored runtime lock directory; they never start its real service. A new test_*.py file fails inventory review until explicitly classified.

Node24 is the chosen CI runtime, tested locally with 24.22.2 (see recorded runtime evidence for exact value). Python3.13 matches existing Docker input and was tested with 3.13.14. Vercel Production override/runtime parity is still unverified; this change does not modify production runtime. Python locks were resolved for Python3.13/Linux x86_64 with hashes; refresh `.in` inputs and both locks deliberately, then refresh `lock-inputs.json`. React retains its existing package-lock. No cloud runtime upgrade is implied.

## Known coverage gap

`backend/tests/test_scene_backgrounds.py` is explicitly deferred. It imports an ignored `output/scene-website-20261024/backend/app/image_edit.py`, requires missing scene assets, and calls `scene_instruction`, which the tracked ImageEditor does not support. It is a candidate-specific test, not a portable test of this Git baseline. The runner prints DEFERRED (not passed); do not present the 78 unit tests as complete backend or live-worker coverage. Resolve source provenance before adding it; do not import unpublished business features to turn CI green.

## Portability fixes and evidence

- shared frontend tests now use backend-relative paths, committed fixture files and the existing local `shared_frontend_proxy.mjs` copied byte-for-byte. Only its exported ephemeral server is used; the 5173 entrypoint is never started.
- Nginx tests use explicit before/after-security and shared-frontend fixtures, not external output/ paths or machine Nginx. Before fixture comes from the 10/23 evidence; shared fixture comes from the local backend copy; after-security fixture is reconstructed by reversing only the known frontend-routing block. Its hash is 6626e135e3053000882667be31def5ed4d90760184d538ec14801d088f63da65. It is a deterministic fixture, not a claim that the historical live machine config was restored.
- Two stale expectations in authorizedPayment.test.ts were aligned with the already-approved 10/26 payment summary (0e61c57 / 0128895 and KT-BOOKING-COPY-V2-20261026). AUTHORIZED is displayed as 已授權，尚未請款; successful booking semantics remain unchanged. No product code changed.
- Initial local run: backend78/MCP16/policy10 passed; React168 passed/2 failed. After test-only correction: React170/170 and build passed. Historical failure logs are retained outside Git. MCP was rechecked in its separate 37-package environment to avoid hidden dependencies from the backend environment.

## Remote activation conditions

CI branch: `ci/independent-services-20261030`. The previous remote run 41472930989 passed all six jobs on 454c1e0.

1. Confirm the connected Vercel project and root directory before pushing.
2. Verify the exact candidate disables deployments on the CI branch and on the retired deploy/react-20261023 branch, enables main, and that the Vercel production branch tracks main. Recheck other projects connected to the repository.
3. Confirm GitHub Actions available allowance / spending policy and authorize the precise branch/run count. The suggested first validation is one run, maximum 60 runner-minutes, no paid overage, no PR or merge; if allowance cannot be verified, stop.
4. Push the reviewed fixed candidate; verify three results and ci-gate on GitHub. A local pass is not evidence of a Linux GitHub-hosted run. Test controlled failures remotely only with a separate bounded run allowance.
5. Protection API currently returns 403 with an upgrade message. Do not change the plan, visibility or billing, and do not claim required checks are active. Phase 1C needs supported capability and an explicit branch/bypass policy.

Official references: [workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax), [Vercel Git deployment controls](https://vercel.com/docs/project-configuration/git-configuration). Action revisions were resolved from official repositories on 2026-10-30 and pinned to full commit SHAs (checkout v4, setup-node v4, setup-python v5). Local actionlint1.7.12 download SHA256 was matched against its published checksum before execution.
