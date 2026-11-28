set working-directory := ".."
set shell := ["bash", "-euo", "pipefail", "-c"]

[positional-arguments]
sdk-performance *args:
    (cd upstream && zig build transit test-operation-fixture -Dsdk-examples=false -Doptimize=ReleaseSafe)
    (cd tests/performance/sdk && zig build -Doptimize=ReleaseSafe)
    python3 -B tests/runner/launch.py tests/performance/sdk/run.py --cli upstream/zig-out/bin/transit --node upstream/zig-out/bin/transit --host upstream/zig-out/bin/transit --zig tests/performance/sdk/zig-out/bin/transit-sdk-performance --wheels .cache/bindings/ReleaseSafe/wheels --node-packages .cache/bindings/ReleaseSafe/node "$@"

[positional-arguments]
sdk-import-cost packages *args:
    python3 -B tests/runner/launch.py tests/performance/sdk/imports.py --node-packages "$1" "${@:2}"

# Measure independent Rust SDK and native implementation edits in a scratch clone.
[positional-arguments]
build-feedback *args:
    python3 -B tests/runner/launch.py tests/runner/build_feedback.py "$@"

# Run the installed Python and Node external fault profile and retain its receipts.
fault-profile:
    python3 -B tests/runner/launch.py tests/sdk/fault_profile.py
