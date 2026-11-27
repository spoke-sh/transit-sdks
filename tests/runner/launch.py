"""Run SDK or pinned Transit fixture drivers without leaking imports to consumers."""
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[2]
SDK_TESTS = ROOT / "tests"
TRANSIT_TESTS = ROOT / "upstream/tests"

if __name__ == "__main__":
    target = (ROOT / sys.argv[1]).resolve()
    if target.suffix != ".py" or not any(target.is_relative_to(p) for p in (SDK_TESTS, TRANSIT_TESTS)):
        raise SystemExit(f"Expected a test driver from the SDK or its pinned Transit fixtures: {target}")
    if not TRANSIT_TESTS.is_dir():
        raise SystemExit("Run just prepare to obtain the pinned Transit fixtures")
    sys.path[:1] = [str(SDK_TESTS), str(TRANSIT_TESTS), str(ROOT)]
    sys.argv = [str(target), *sys.argv[2:]]
    runpy.run_path(str(target), run_name="__main__")
