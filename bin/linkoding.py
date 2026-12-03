"""Run the bundled Linkoder codecs off the UI thread, with a deadline for each process."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
from urllib.parse import urlsplit

WORKER = Path(__file__).resolve().parent / "linkoding" / "worker.cjs"
SLOTS = threading.BoundedSemaphore(12)
CAP = 1_000_000
OVERSIZE = "!oversize"


def base(value, default):
    value = str(value or "").strip().rstrip("/") or default
    url = value if "://" in value else "https://" + value
    parts = urlsplit(url)
    if (parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None
            or parts.password is not None or any(c.isspace() or ord(c) < 32 or c in "\\?#" for c in url)):
        raise ValueError("Enter a host and optional path, without a query or fragment")
    _ = parts.port
    return url + "/"


def dispatch(mode, version, attempt):
    # linkodec's effective JOB_TIMEOUT is 15s. An explicit Make never enters the ladder.
    if mode == "make":
        code = attempt({"make": True})
    else:
        primary = {mode: True, "version": version}
        try:
            code = attempt(primary)
        except subprocess.TimeoutExpired:
            code = attempt({"version": 4})
        except (OSError, RuntimeError):
            code = attempt(primary)  # Transport failure: same route, fresh worker.
        else:
            if code == OVERSIZE or len(code.encode("utf-8")) > CAP:
                code = attempt({mode: True, "version": 3, "b64Src": True})
    if code == OVERSIZE or len(code.encode("utf-8")) > CAP:
        raise ValueError("Encoded link exceeds 1,000,000 bytes")
    if not code.startswith("#") or "\n" in code:
        raise ValueError("Encoder did not return a fragment")
    return code


def encode(req, env):
    source = Path(req["path"])
    variant, mode = req.get("variant"), req.get("mode")
    if not source.is_absolute() or not source.is_file():
        raise ValueError("Select a regular file to link")
    if mode not in ("safe", "rich", "make") or variant not in ("v1","v2","v3","v4"):
        raise ValueError("Select a Linkoder mode and version")
    link = base(req.get("linkBase"), "a.shel.sh")
    make = base(req.get("makeBase"), "app.shel.sh/make")
    # Resolve once to an absolute executable; never run npx or install packages.
    runtime = next((p for n in ("bun", "node") if (p := shutil.which(n, path=env["PATH"])) and os.path.isabs(p)), None)
    if not runtime:
        raise ValueError("Linkoding needs the local Bun or Node JavaScript runtime")
    def attempt(flags):
        job = dict(flags, path=str(source), name=source.name, makeBase=make)
        result = subprocess.run([runtime, str(WORKER)], input=json.dumps(job).encode("ascii"), cwd=WORKER.parent,
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8","replace").strip()[:1000] or "Encoder failed")
        return result.stdout.decode("utf-8").rstrip("\n")
    if not SLOTS.acquire(timeout=15):
        raise ValueError("All Linkoding workers are busy; try again")
    try:
        code = dispatch(mode, int(variant[1]), attempt)
    finally:
        SLOTS.release()
    return {"code": code, "url": (make if code.startswith("#share:") else link) + code}
