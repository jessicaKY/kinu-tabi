"""Do not let cancelled, missing, failed or unexpected skipped jobs pass."""
import json
import os
import sys

SERVICES = ("frontend", "backend", "mcp")

def failures(needs):
    errors = []
    for job in ("changes", "ci-policy"):
        if needs.get(job, {}).get("result") != "success":
            errors.append(f"{job} did not succeed")
    outputs = needs.get("changes", {}).get("outputs", {})
    for service in SERVICES:
        required = outputs.get(service)
        result = needs.get(service + "-ci", {}).get("result")
        if required not in ("true", "false"):
            errors.append(f"{service}: missing or invalid selection")
        elif required == "true" and result != "success":
            errors.append(f"{service}: required job returned {result}")
        elif required == "false" and result not in ("skipped", "success"):
            errors.append(f"{service}: unselected job returned {result}")
    return errors

if __name__ == "__main__":
    errors = failures(json.loads(os.environ["CI_NEEDS"]))
    print("\n".join(errors) if errors else "All required independent CI jobs passed.")
    sys.exit(bool(errors))
