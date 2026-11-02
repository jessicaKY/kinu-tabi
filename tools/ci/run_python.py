"""Run reviewed unit tests without host credentials, external sockets or real DBs.

This is a trusted-test tripwire, not an OS sandbox for adversarial code.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
POLICY = Path(__file__).with_name("test-policy.json")

def clean_environment(home):
    return {
        "PATH": os.environ.get("PATH", os.defpath), "HOME": home,
        "TMPDIR": home, "LANG": "en_US.UTF-8", "CI": "true",
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
        "PYTHONUNBUFFERED": "1", "RUN_3DS_INTEGRATION": "false",
        "DATABASE_URL": "postgresql+psycopg://ci:ci@127.0.0.1:1/ci",
        "MCP_API_BASE_URL": "http://127.0.0.1:1",
        "MCP_ALLOWED_HOSTS": "testserver,localhost,127.0.0.1",
        "NODE_OPTIONS": "--require=" + str(Path(__file__).with_name("node-network-guard.cjs")),
    }

def run(service, check_isolation=False):
    policy = json.loads(POLICY.read_text())[service]
    folder = ROOT / ("backend/tests" if service == "backend" else "mcp-preview")
    found = {p.name for p in folder.glob("test_*.py")}
    accounted = set(policy["include"]) | set(policy["deferred"])
    if found != accounted or set(policy["include"]) & set(policy["deferred"]):
        raise RuntimeError("Test inventory changed; review safety policy: " + repr(found ^ accounted))
    for name, reason in policy["deferred"].items():
        print(f"DEFERRED (not passed): {name}: {reason}", flush=True)
    sys.path[:0] = [str(ROOT / "backend"), str(folder), str(ROOT / "mcp-preview")]
    denied = []
    def audit(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"):
            denied.append(event)
            raise PermissionError("CI forbids real network/DB connections; use an in-process mock")
        if event == "subprocess.Popen":
            executable, argv, _, _ = args
            if Path(executable).name != "node" or not isinstance(argv, (list, tuple)) or argv[1:3] != ["--input-type=module", "-e"]:
                denied.append(event)
                raise PermissionError("CI forbids starting services or deployment processes")
    sys.addaudithook(audit)
    def reject(*args, **kwargs):
        denied.append("database-or-provider-credentials")
        raise PermissionError("CI forbids database connections and credential discovery")
    with ExitStack() as stack:
        # These are installed before any app/test import. Fake engines/transports remain usable.
        import google.auth
        stack.enter_context(patch.object(google.auth, "default", reject))
        if service == "backend":
            import sqlalchemy.engine
            import psycopg
            stack.enter_context(patch.object(sqlalchemy.engine.Engine, "connect", reject))
            stack.enter_context(patch.object(psycopg, "connect", reject))
        if check_isolation:
            expected = 3 if service == "mcp" else 4
            checks = [lambda: socket.getaddrinfo("ci-network.invalid", 443),
                      lambda: google.auth.default(),
                      lambda: subprocess.Popen(["sh", "-c", "exit 99"])]
            if service == "backend":
                checks.append(lambda: sqlalchemy.create_engine("postgresql+psycopg://ci:ci@127.0.0.1:1/ci").connect())
            for check in checks:
                try:
                    check()
                except PermissionError:
                    continue
                raise RuntimeError("Isolation guard allowed a forbidden operation")
            if len(denied) != expected:
                raise RuntimeError("Isolation guard evidence incomplete")
            print(f"Isolation negative checks passed: {expected}; no connection/process was made")
            return 0
        suite = unittest.TestSuite()
        for filename in policy["include"]:
            suite.addTests(unittest.defaultTestLoader.loadTestsFromName(filename[:-3]))
        if not suite.countTestCases():
            raise RuntimeError("Empty suite is not a successful CI run")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    if denied:
        print("Isolation violations:", denied, file=sys.stderr)
    return 0 if result.wasSuccessful() and not denied else 1

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("service", choices=("backend", "mcp"))
    parser.add_argument("--isolated-child", action="store_true")
    parser.add_argument("--check-isolation", action="store_true")
    args = parser.parse_args()
    if args.isolated_child:
        raise SystemExit(run(args.service, args.check_isolation))
    with tempfile.TemporaryDirectory(prefix="kinu-ci-") as home:
        env = clean_environment(home)
        # MCP's local_service tests touch only their temporary lock/runtime directory.
        raise SystemExit(subprocess.call([sys.executable, "-I", str(Path(__file__).resolve()), args.service, "--isolated-child"] + (["--check-isolation"] if args.check_isolation else []), cwd=ROOT, env=env))
