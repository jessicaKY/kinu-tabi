"""Use lockfile dependencies, a clean environment and test-only network tripwires."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", type=Path, default=ROOT / "react")
    args = parser.parse_args()
    project = args.project_dir.resolve()
    if any(p.name != ".env.example" for p in project.glob(".env*")):
        raise SystemExit("CI refuses local Vite environment files; use the clean Git source")
    if (project / "node_modules").is_symlink():
        raise SystemExit("CI refuses to replace shared node_modules; use a clean temporary checkout")
    with tempfile.TemporaryDirectory(prefix="kinu-frontend-ci-") as home:
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": home, "TMPDIR": home,
               "CI": "true", "LANG": "en_US.UTF-8", "npm_config_cache": str(Path(home) / "npm-cache")}
        subprocess.run(["node", "--version"], check=True, env=env)
        # Install phase is the only phase allowed to download dependency artifacts.
        subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=project, env=env, check=True)
        env["NODE_OPTIONS"] = "--require=" + str(Path(__file__).with_name("node-network-guard.cjs"))
        for command in (["npm", "test"], ["npm", "run", "build"]):
            subprocess.run(command, cwd=project, env=env, check=True)
