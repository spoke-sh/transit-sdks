"""Prepare the pinned Transit test and native build inputs in a private checkout."""
import argparse
import fcntl
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "upstream"
URL = "https://github.com/spoke-sh/transit.git"


def revision():
    lock = json.loads((ROOT / "flake.lock").read_text())
    nodes = lock["nodes"]
    locked = nodes[nodes[lock["root"]]["inputs"]["transit"]]["locked"]["rev"]
    selected = os.environ.get("SDK_TRANSIT_REVISION") or locked
    if not re.fullmatch("[0-9a-f]{40}", selected):
        raise ValueError("SDK_TRANSIT_REVISION must be a full immutable Git commit")
    return selected


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def verify(checkout, expected):
    if git(checkout, "rev-parse", "HEAD") != expected or git(checkout, "status", "--porcelain"):
        raise SystemExit(f"Expected a clean Transit checkout at {expected} in {checkout}")
    if (checkout / "sdks").exists() or (checkout / "tests/sdk").exists():
        raise SystemExit(f"Upstream contains SDK sources in {checkout}")
    if (checkout / "VERSION").read_bytes() != (ROOT / "VERSION").read_bytes():
        raise SystemExit("SDK package version differs from pinned Transit VERSION")


def prepare(source, expected):
    if Path(source).is_dir():
        source = str(Path(source).resolve())
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    with (cache / "prepare.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not RUNTIME.exists():
            with tempfile.TemporaryDirectory(dir=cache) as temporary:
                checkout = Path(temporary) / "upstream"
                subprocess.run(["git", "init", "-q", checkout], check=True)
                git(checkout, "fetch", "--quiet", "--no-tags", "--depth=1", source, expected)
                git(checkout, "sparse-checkout", "set", "--no-cone", "/*", "!/sdks/",
                    "!/bindings/", "!/tests/sdk/", "!/tests/performance/sdk/",
                    "!/examples/station-sdk/", "!/examples/go-client/")
                git(checkout, "checkout", "--quiet", "--detach", expected)
                verify(checkout, expected)
                checkout.rename(RUNTIME)
        verify(RUNTIME, expected)
    print(f"Transit inputs {expected} in {RUNTIME}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=URL, help="Git repository containing the locked commit")
    source = parser.parse_args().source
    prepare(str(Path(source).resolve()) if Path(source).exists() else source, revision())
