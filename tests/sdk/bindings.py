"""Run the current runtime ABI with the SDK conformance observer attached."""
import sys

from interfaces.native.bindings import run
from sdk.sdk_scenarios import check


if __name__ == "__main__":
    run(*sys.argv[1:], observe_blocked=lambda observed: check('decode-failure', observed))
