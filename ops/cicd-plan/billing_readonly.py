#!/usr/bin/env python3
"""Read-only GitHub billing access. Run --setup yourself in a local Terminal."""
import argparse
import getpass
import json
import os
from pathlib import Path
import stat
import sys
from datetime import datetime, timezone
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

ACCOUNT = "jessicaKY"
TOKEN_PATH = Path.home() / ".config" / "kinu-tabi" / "github-billing-token"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def api(path, token):
    request = Request("https://api.github.com/" + path, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "User-Agent": "kinu-billing-readonly",
    })
    try:
        with build_opener(NoRedirect).open(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError("GitHub HTTP " + str(error.code) + "; check Plan: read permission and billing API availability.") from None
    except (URLError, TimeoutError):
        raise RuntimeError("GitHub request unavailable; usage remains unknown.") from None

def capture(token):
    user = api("user", token)
    if user.get("login", "").lower() != ACCOUNT.lower():
        raise RuntimeError("Credential belongs to a different account.")
    now = datetime.now(timezone.utc)
    path = "users/" + ACCOUNT + "/settings/billing/usage?year=" + str(now.year) + "&month=" + str(now.month)
    data = api(path, token)
    if not isinstance(data, dict) or not isinstance(data.get("usageItems"), list):
        raise RuntimeError("Unrecognized billing response; usage remains unknown.")
    fields = ("date", "product", "sku", "quantity", "unitType", "pricePerUnit",
              "grossAmount", "discountAmount", "netAmount", "repositoryName")
    return {"account": ACCOUNT, "observedAt": now.isoformat(),
            "queryYear": now.year, "queryMonth": now.month,
            "accountPlan": (user.get("plan") or {}).get("name"),
            "source": path,
            "usageItems": [{k: row[k] for k in fields if k in row} for row in data["usageItems"]],
            "note": "Raw monthly report, not yet a validated billing-cycle percentage. Net paid amount is not consumed included compute. Do not treat missing rows as zero without verifying API coverage and billing period."}

def secure_load():
    fd = os.open(str(TOKEN_PATH), os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise RuntimeError("Credential file must be owned by this user with mode 0600.")
        return stream.read().strip()

def setup():
    if not sys.stdin.isatty():
        raise RuntimeError("Setup requires your local interactive Terminal; never paste the token into chat.")
    if TOKEN_PATH.exists() or TOKEN_PATH.is_symlink():
        raise RuntimeError("Credential file already exists; run --check. No credential overwritten.")
    token = getpass.getpass("Paste GitHub fine-grained Plan: read token (hidden): ").strip()
    if not token or any(c.isspace() for c in token):
        raise RuntimeError("Invalid token format.")
    result = capture(token)
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(TOKEN_PATH), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(token + "\n")
    result["credentialSaved"] = True
    result["credentialPath"] = str(TOKEN_PATH)
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--setup", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        result = setup() if args.setup else capture(secure_load())
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (RuntimeError, OSError, ValueError) as error:
        print(json.dumps({"status": "unknown", "error": str(error)}, ensure_ascii=False))
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
