"""Conservative service selection; a missing base or unknown path selects all."""
import json
import os
from pathlib import Path
import subprocess

SERVICES = ("frontend", "backend", "mcp")

def classify(paths):
    selected = set()
    if not paths:
        return dict.fromkeys(SERVICES, True)
    for path in paths:
        if path.startswith("react/"):
            selected.add("frontend")
        elif path in ("tools/contracts/booking-openapi.json", "tools/contracts/booking_schema.py"):
            selected.add("backend")
        elif path.startswith("backend/"):
            selected.update(("backend", "mcp"))
        elif path.startswith("mcp-preview/"):
            selected.add("mcp")
        elif path.startswith("docs/") or path in ("README.md", "AGENTS.md"):
            continue
        else:
            selected.update(SERVICES)
    return {name: name in selected for name in SERVICES}

def selection(event_name, event):
    if event_name == "pull_request":
        base = event.get("pull_request", {}).get("base", {}).get("sha")
    elif event_name == "push":
        base = event.get("before")
    else:
        base = None
    if not base or len(base) != 40 or set(base) == {"0"} or any(c not in "0123456789abcdef" for c in base):
        return dict.fromkeys(SERVICES, True)
    try:
        # Rename detection disabled: both deleted and added paths must be considered.
        paths = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--"]).decode().split("\0")
    except (subprocess.CalledProcessError, UnicodeError):
        return dict.fromkeys(SERVICES, True)
    return classify([p for p in paths if p])

if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    result = selection(os.environ["GITHUB_EVENT_NAME"], event)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        for name, needed in result.items():
            output.write(f"{name}={str(needed).lower()}\n")
    print(json.dumps(result))
