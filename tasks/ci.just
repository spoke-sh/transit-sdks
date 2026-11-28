set working-directory := ".."
set shell := ["bash", "-euo", "pipefail", "-c"]

checks:
    python3 -B tests/sdk/workflow_check.py
    python3 -B tests/runner/launch.py tests/sdk/catalog_check.py
    python3 -B tests/runner/launch.py tests/sdk/test_catalog_tasks.py
    nixfmt --check flake.nix nix/*.nix
    git ls-files -z '*.zig' '*.zon' | xargs -0 zig fmt --check
    just versions bindings::check bindings::node-check
    python3 -B tests/runner/launch.py tests/sdk/test_release.py
    python3 -B tests/runner/launch.py tests/sdk/test_build_feedback.py
    python3 -B tests/runner/launch.py tests/sdk/test_feedback.py
    python3 -B tests/runner/launch.py tests/sdk/binding_schema_types.py
    python3 -B tests/runner/launch.py tests/performance/sdk/test_report.py

sdks-conformance:
    just bindings::native bindings::logical-test bindings::sdk-interop bindings::grpc-faults bindings::connector-preparation
    just bindings::zig-test

sdks-scripting:
    just bindings::python-test bindings::node-sdk-test bindings::ruby-sdk-test

sdks-systems:
    just bindings::rust-sdk-test bindings::go-sdk-test bindings::c-sdk-test

sdks-managed:
    just bindings::java-sdk-test bindings::dotnet-sdk-test bindings::beam-sdk-test
