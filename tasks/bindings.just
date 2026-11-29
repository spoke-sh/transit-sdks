set shell := ["bash", "-euo", "pipefail", "-c"]
set working-directory := ".."

[default]
_default:
    @just --list bindings

# Focus on one installed SDK boundary; raw is the shortest live feedback loop.
[positional-arguments]
feedback language *args:
    python3 -B tests/runner/launch.py tests/sdk/feedback.py "$@"

# Resolve the immutable ReleaseSafe client fixture set and record its identity.
build:
    python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe

# Build portable glibc 2.28 packages for GitHub Releases, without publishing.
[positional-arguments]
release-build output:
    python3 -B bindings/release.py "$1"

# Qualify those installed packages through their owning raw/Station consumers.
[positional-arguments]
release-test packages runtime *args:
    python3 -B tests/runner/launch.py tests/sdk/release.py "$@"

# Build the archived SDK's actual application, then exercise install and replacement.
[positional-arguments]
release-zig archive runtime:
    # This private driver runs on the build host with its pinned OpenSSL loader.
    # release_zig.py still builds the archived application for the musl target.
    if [ -z "${TEST_TRANSIT_OPERATIONS:-}" ]; then (cd upstream && zig build test-operation-fixture -Doptimize=ReleaseSafe -Dsdk-examples=false -j2); fi
    python3 -B tests/runner/launch.py tests/sdk/release_zig.py "$@"

# Regenerate declarations and shared schemas from the reviewed Zig ABI exports.
generate:
    (cd upstream && zig build client-contract -Dsdk-examples=false | python3 -B packages/zig/transit-client/generate.py)
    (cd upstream && zig build station-contract -Dsdk-examples=false | python3 -B packages/zig/transit-station-bindings/generate.py)
    python3 -B bindings/generate.py --write
    vp exec node bindings/node_validators.mjs

check:
    (cd upstream && zig build client-contract -Dsdk-examples=false | python3 -B packages/zig/transit-client/generate.py)
    (cd upstream && zig build station-contract -Dsdk-examples=false | python3 -B packages/zig/transit-station-bindings/generate.py)
    python3 -B bindings/generate.py
    vp exec node bindings/node_validators.mjs --check

# Qualify native and port ownership, codecs and durable capture.
native:
    python3 -B tests/runner/launch.py tests/sdk/domain.py native

# Qualify every implemented language; enter nix develop .#bindings first.
# Station SDK schedules use ReleaseSafe bindings/hosts and a ReleaseSafe node
# for the bounded disk-backed query workload. Deadlines and assertions are fixed.
test: native python-test node-sdk-test rust-sdk-test go-sdk-test ruby-sdk-test c-sdk-test java-sdk-test dotnet-sdk-test beam-sdk-test sdk-interop

# Build the Go module and its matching explicit native installation.
go-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py go python3 -B bindings/build_go.py .cache/bindings/ReleaseSafe/go --native-prefix "$native_prefix"

# Run Go ownership, recovery and race checks against the actual native library.
go-check:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    go version
    test -z "$(gofmt -l sdks/go tests/sdk/consumers/go/go_client_sdk examples/go-client)"
    (cd sdks/go && GOTOOLCHAIN=local GOWORK=off go vet ./...)
    (cd sdks/go && TRANSIT_GO_TEST_NATIVE_DIRECTORY="$native_prefix/lib" GOTOOLCHAIN=local GOWORK=off GOEXPERIMENT=cgocheck2 go test -race ./...)
    # The additive Serving process port links OpenSSL, independent
    # of the portable raw-client/Station library publication above.
    (cd upstream && zig build transit-serving-client -Doptimize=ReleaseSafe -Dsdk-examples=false --prefix ../.cache/bindings/ReleaseSafe/serving)
    (cd sdks/go && TRANSIT_SERVING_CLIENT="$PWD/../..//.cache/bindings/ReleaseSafe/serving/bin/transit-serving-client" GOTOOLCHAIN=local GOWORK=off go test -race -tags serving_native ./serving)

# Compile an installed external Go consumer and run the shared disk-backed proof.
go-sdk-test: go-build go-check
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/consumers/go/go_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/go

# Requires the installed language artifacts from the corresponding *-build tasks.
# C exercises C/C++; BEAM exercises Erlang/Elixir. Select with --family.
[positional-arguments]
query-failures *args:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_query_failures.py --native-prefix "$native_prefix" --node "$authority_prefix/bin/transit" "$@"

# Validate the current Node adapters and their asynchronous port transport.
node-check:
    vp exec node bindings/node_validators.mjs --check
    vp exec node --test bindings/node_validators.test.mjs
    cd sdks/ts/transit-client && vp check
    vp exec --filter @transit/client node --test src/errors.test.ts src/port.test.ts
    # Station imports the package's emitted declarations and runtime exports.
    vp exec --filter @transit/client tsc
    cp sdks/ts/transit-client/src/validators.{js,d.ts} sdks/ts/transit-client/dist/
    cd sdks/ts/transit-station-sdk && vp check
    vp exec --filter @transit/station tsc --noEmit
    vp exec --filter @transit/station node --disallow-code-generation-from-strings --input-type=module -e 'await import("./src/index.ts")'
    vp exec --filter @transit/station node --test src/scope.test.ts src/behavior.test.ts src/catalog.test.ts src/unified.test.ts src/relational.test.ts src/replay.test.ts

# Build version-matched Python wheels, including separate native dependencies.
python-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py python python3 -B bindings/build_python.py .cache/bindings/ReleaseSafe/wheels --native-prefix "$native_prefix"

# Type-check public APIs and run a clean wheel consumer outside the checkout.
python-test: python-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    PYTHONPATH=sdks/python/transit-client:sdks/python/transit-station python3 -B tests/runner/launch.py tests/sdk/consumers/python/python_relational_values.py upstream/packages/zig/transit-fuze/src/fixtures/companion-values.json
    PYTHONPATH=sdks/python/transit-client:sdks/python/transit-station python3 -B tests/runner/launch.py tests/sdk/consumers/python/python_handler_tables.py
    PYTHONPATH=sdks/python/transit-client:sdks/python/transit-station:examples/station-sdk/python python3 -B tests/runner/launch.py tests/sdk/sdk_table_work.py
    PYTHONPATH=sdks/python/transit-client python3 -B tests/runner/launch.py tests/sdk/consumers/python/python_diagnostic_errors.py "${native_prefix}/lib/libtransit_client.so"
    mypy --strict sdks/python/transit-native-client/transit_native_client sdks/python/transit-native-station/transit_native_station sdks/python/transit-client/transit_client
    mypy --config-file sdks/python/transit-station/pyproject.toml sdks/python/transit-client/transit_client sdks/python/transit-station/transit_station examples/station-sdk/python/transit_sdk_examples
    python3 -B tests/runner/launch.py tests/sdk/consumers/python/python_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/wheels
    python3 -B tests/runner/launch.py tests/sdk/consumers/python/python_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/wheels "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language python
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-python
    python3 -B tests/runner/launch.py tests/sdk/domain.py relational python
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/wheels --language python

# Build installed Node SDK tarballs with independent native artifacts.
node-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py node python3 -B bindings/build_node.py .cache/bindings/ReleaseSafe/node --native-prefix "$native_prefix"

# Qualify installed relational SQL callers through the shared Zig owner.
relational-node: node-build node-check
    python3 -B tests/runner/launch.py tests/sdk/domain.py relational node

relational-python: python-build
    PYTHONPATH=sdks/python/transit-client:sdks/python/transit-station python3 -B tests/runner/launch.py tests/sdk/consumers/python/python_relational_values.py upstream/packages/zig/transit-fuze/src/fixtures/companion-values.json
    mypy --config-file sdks/python/transit-station/pyproject.toml sdks/python/transit-client/transit_client sdks/python/transit-station/transit_station
    python3 -B tests/runner/launch.py tests/sdk/domain.py relational python

# Qualify public Node clients/runners through the shared real-authority schedules.
node-sdk-test: node-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    vp exec node --test bindings/node_validators.test.mjs
    (cd sdks/ts/transit-client && vp check)
    vp exec --filter @transit/client tsc --noEmit
    (cd sdks/ts/transit-station-sdk && vp check)
    vp exec --filter @transit/station tsc --noEmit
    vp exec --filter @transit/station node --disallow-code-generation-from-strings --input-type=module -e 'await import("./src/index.ts")'
    vp exec --filter @transit/station node --test src/scope.test.ts src/behavior.test.ts src/catalog.test.ts src/unified.test.ts src/relational.test.ts src/replay.test.ts
    (cd examples/station-sdk/typescript && vp check)
    vp exec --filter @transit/sdk-examples tsc --noEmit
    python3 -B tests/runner/launch.py tests/sdk/consumers/node/node_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/node
    python3 -B tests/runner/launch.py tests/sdk/consumers/node/node_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/node "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language node
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-node
    python3 -B tests/runner/launch.py tests/sdk/domain.py relational node
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/node --language node

# Qualify installed logical values and Arrow ownership outside the checkout.
logical-test: python-build node-build
    python3 -B tests/runner/launch.py tests/sdk/sdk_logical.py python node

# Build independent Rust source crates with their embedded native artifact.
rust-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    cargo fetch --locked --manifest-path sdks/rust/transit-client/Cargo.toml
    cargo fetch --locked --manifest-path sdks/rust/transit-station-sdk/Cargo.toml
    cargo fetch --locked --manifest-path examples/station-sdk/rust/Cargo.toml
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py rust python3 -B bindings/build_rust.py .cache/bindings/ReleaseSafe/rust --native-prefix "$native_prefix"

# Stress installed Rust runner destruction on fresh malformed inputs.
rust-lifetime cases="128": rust-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/consumers/rust/rust_station_lifetime.py --cases {{quote(cases)}} --node "$authority_prefix/bin/transit" --cli "$native_prefix/tests/native-client-fixture" --library "$native_prefix/lib/libtransit_client.so" --artifacts .cache/bindings/ReleaseSafe/rust

# Build clean Rust consumers; run from the bindings shell.
rust-sdk-test: rust-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    cargo fmt --manifest-path sdks/rust/transit-client/Cargo.toml --check
    cargo fmt --manifest-path sdks/rust/transit-native-client/Cargo.toml --check
    cargo fmt --manifest-path sdks/rust/transit-native-station/Cargo.toml --check
    cargo fmt --manifest-path sdks/rust/transit-station-sdk/Cargo.toml --check
    cargo fmt --manifest-path examples/station-sdk/rust/Cargo.toml --check
    python3 -B tests/runner/launch.py tests/sdk/consumers/rust/rust_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/rust
    python3 -B tests/runner/launch.py tests/sdk/consumers/rust/rust_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/rust "${native_prefix}/bin/transit-station-http-worker" "${native_prefix}/bin/transit-station-grpc-worker"
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-rust
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/rust --language rust

# Build independent Ruby gems; native executables remain separate dependencies.
ruby-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py ruby python3 -B bindings/build_ruby.py .cache/bindings/ReleaseSafe/ruby --native-prefix "$native_prefix"

# Syntax checks and installed public Ruby client/authority schedules.
ruby-sdk-test: ruby-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    ruby -Isdks/ruby/transit-client/lib -Isdks/ruby/transit-station/lib tests/sdk/consumers/ruby/ruby_handler_tables.rb
    ruby -c sdks/ruby/transit-client/lib/transit/client.rb
    ruby -c sdks/ruby/transit-client/lib/transit/client/values.rb
    ruby -c sdks/ruby/transit-client/lib/transit/client/worker.rb
    ruby -c sdks/ruby/transit-client/lib/transit/client/port.rb
    ruby -c sdks/ruby/transit-client/lib/transit/client/operations.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/values.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/bridge.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/http.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/behavior.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/catalog_values.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/logical.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/catalog.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/replay.rb
    ruby -c examples/station-sdk/ruby/lib/transit/sdk_examples.rb
    ruby -c examples/station-sdk/ruby/lib/transit/sdk_examples/codecs.rb
    ruby -c examples/station-sdk/ruby/bin/transit-ruby-counter
    python3 -B tests/runner/launch.py tests/sdk/consumers/ruby/ruby_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/ruby
    python3 -B tests/runner/launch.py tests/sdk/consumers/ruby/ruby_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/ruby "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language ruby
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-ruby
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/ruby --language ruby

# Build independent C/C++ prefixes with standard pkg-config metadata.
c-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    sdk_prefix=$(python3 -B tasks/c_prefix.py)
    (cd sdks/cpp/transit-client && zig build check -Doptimize=ReleaseSafe)
    (cd sdks/cpp/transit-station-sdk && zig build check -Doptimize=ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py c python3 -B bindings/build_c.py .cache/bindings/ReleaseSafe/c --native-prefix "$native_prefix" --sdk-prefix "$sdk_prefix"

# Compile installed public C and C++ consumers and run the shared raw schedule.
c-sdk-test: c-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    zig fmt --check sdks/c sdks/cpp/transit-client sdks/cpp/transit-station-sdk examples/station-sdk/c examples/station-sdk/cpp
    python3 -B tests/runner/launch.py tests/sdk/consumers/c/c_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/c
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/c
    python3 -B tests/runner/launch.py tests/sdk/consumers/c/c_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/c "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language c
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-c
    python3 -B tests/runner/launch.py tests/sdk/consumers/c/c_logical_values.py .cache/bindings/ReleaseSafe/c

# Qualify owned recursive models through installed C11 and C++17 consumers.
logical-c: c-build
    python3 -B tests/runner/launch.py tests/sdk/consumers/c/c_logical_values.py .cache/bindings/ReleaseSafe/c

# Build independent Java JARs and POM manifests with the pinned JDK/Gson.
java-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py java python3 -B bindings/build_java.py .cache/bindings/ReleaseSafe/java --native-prefix "$native_prefix"

# Compile installed public Java consumers outside the checkout.
java-sdk-test: java-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/consumers/java/java_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/java
    python3 -B tests/runner/launch.py tests/sdk/consumers/java/java_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/java "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language java
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-java
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/java --language java

# Build isolated .NET NuGet packages with exact native dependencies.
dotnet-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py dotnet python3 -B bindings/build_dotnet.py .cache/bindings/ReleaseSafe/dotnet --native-prefix "$native_prefix"

# Qualify owned recursive .NET logical models in an isolated package consumer.
logical-dotnet: dotnet-build
    python3 -B tests/runner/launch.py tests/sdk/consumers/dotnet/dotnet_logical_values.py .cache/bindings/ReleaseSafe/dotnet

# Restore public raw/Station/example NuGet artifacts into clean consumers.
dotnet-sdk-test: dotnet-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/consumers/dotnet/dotnet_logical_values.py .cache/bindings/ReleaseSafe/dotnet
    python3 -B tests/runner/launch.py tests/sdk/consumers/dotnet/dotnet_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/dotnet
    python3 -B tests/runner/launch.py tests/sdk/consumers/dotnet/dotnet_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/dotnet "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language dotnet
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-dotnet
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/dotnet --language dotnet

# Build separate standard OTP client/Station applications, examples and native artifacts.
beam-build:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/package_phase.py beam python3 -B bindings/build_beam.py .cache/bindings/ReleaseSafe/beam --native-prefix "$native_prefix"

# Qualify recursive logical models from installed Erlang and Elixir artifacts.
logical-beam: beam-build
    python3 -B tests/runner/launch.py tests/sdk/consumers/beam/beam_logical_values.py .cache/bindings/ReleaseSafe/beam

# Compile clean Erlang consumers and execute both public BEAM language schedules.
beam-sdk-test: beam-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/consumers/beam/beam_logical_values.py .cache/bindings/ReleaseSafe/beam
    ERL_FLAGS='+S 2:2 +SDcpu 1 +SDio 1' mix format --check-formatted sdks/beam/transit-client-elixir/lib/client.ex sdks/beam/transit-client-elixir/mix.exs sdks/beam/transit-station-elixir/lib/*.ex sdks/beam/transit-station-elixir/mix.exs examples/station-sdk/elixir/lib/*.ex examples/station-sdk/elixir/mix.exs tests/sdk/consumers/elixir/elixir_client_sdk.exs tests/sdk/consumers/elixir/elixir_station_adapter.ex tests/sdk/consumers/elixir/elixir_http_adapter.ex tests/sdk/consumers/elixir/elixir_grpc_adapter.ex tests/sdk/consumers/elixir/elixir_logical_values.exs
    python3 -B tests/runner/launch.py tests/sdk/consumers/beam/beam_client_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/beam
    python3 -B tests/runner/launch.py tests/sdk/consumers/beam/beam_station_sdk.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe/beam "${native_prefix}/bin/transit-station-http-worker"
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language beam
    export TRANSIT_SDK_BUILT=1
    just bindings::direct-catalog-beam
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/beam --language erlang
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe/beam --language elixir

# Every public language serves and requests a foreign peer through installed APIs.
sdk-interop: python-build node-build rust-build ruby-build c-build java-build dotnet-build beam-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/domain.py examples .cache/bindings/ReleaseSafe --ring
    python3 -B tests/runner/launch.py tests/sdk/sdk_public_interop.py "${authority_prefix}/tests/native-authority-fixture" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe .cache/verification/m11-public-interop.json

# Every installed catalog caller explicitly selects a non-inherited data role.
authorization: direct-catalog-python direct-catalog-node direct-catalog-rust direct-catalog-ruby direct-catalog-c direct-catalog-java direct-catalog-dotnet direct-catalog-beam

# Qualify installed HTTP/gRPC outcome diagnostics and recovery in every SDK.
connector-outcomes: python-build node-build rust-build ruby-build c-build java-build dotnet-build beam-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-http-worker" .cache/bindings/ReleaseSafe --protocol http
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe

# Retain original accepted-call preparation failures across lost receipts and restart.
connector-preparation: python-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-http-worker" .cache/bindings/ReleaseSafe --protocol http --language python --preparation-failure
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language python --preparation-failure

# Crash after public RPC output commit and preserve a retired caller destination.
grpc-faults: python-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language python --fault published
    python3 -B tests/runner/launch.py tests/sdk/sdk_grpc_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-grpc-worker" .cache/bindings/ReleaseSafe --language python --fault retirement

# Qualify Document scoped jobs and read-only native/port consumers.
document-native:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    PYTHONPATH=sdks/python/transit-station:sdks/python/transit-client python3 -B tests/runner/launch.py tests/sdk/station_document_abi.py "${authority_prefix}/tests/native-authority-fixture" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_station.so" "${native_prefix}/lib/libtransit_client.so" "${native_prefix}/bin/transit-station-host"

# Installed Python Document types, scoped changes, retained reads and host loss.
document-python: python-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language python

# Installed Node Document values, scoped ownership, retained reads and host loss.
document-node: node-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    vp exec --filter @transit/station tsc --noEmit
    vp exec --filter @transit/station node --test src/document.test.ts
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language node

# Installed Ruby Document values, scoped changes and joined reader destruction.
document-ruby: ruby-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    ruby -c sdks/ruby/transit-station/lib/transit/station/document.rb
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language ruby

# Installed Rust Document values and compiler-enforced owner/reader lifetimes.
document-rust: rust-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    cargo fmt --manifest-path sdks/rust/transit-station-sdk/Cargo.toml --check
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language rust

# Installed C11/C++17 Document handlers, owned values and reader lifetimes.
document-c: c-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language c

# Installed Java Document values, scoped jobs and asynchronous joined reads.
document-java: java-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language java

# Installed .NET Document values, scoped jobs, cancellation and joined disposal.
document-dotnet: dotnet-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language dotnet

# Installed Erlang and Elixir Document APIs share the native merge implementation.
document-beam: beam-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    authority_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare authority --optimize ReleaseSafe)
    mix format --check-formatted sdks/beam/transit-station-elixir/lib/document.ex tests/sdk/consumers/elixir/elixir_document_adapter.ex
    python3 -B tests/runner/launch.py tests/sdk/sdk_document_runner.py "${authority_prefix}/bin/transit" "${native_prefix}/tests/native-client-fixture" "${native_prefix}/lib/libtransit_client.so" .cache/bindings/ReleaseSafe --language beam

# Python sync/async direct capture, independent native progress and rotated-credential results.
direct-captured-python:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    PYTHONPATH=sdks/python/transit-client:sdks/python/transit-station python3 -B tests/runner/launch.py tests/sdk/domain.py captured --python-native "${native_prefix}/lib"

# Ruby public port caller over direct Table lookup, capture and recovered results.
direct-captured-ruby: ruby-build
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    python3 -B tests/runner/launch.py tests/sdk/domain.py captured --ruby-packages .cache/bindings/ReleaseSafe/ruby

# Installed JAR/NuGet callers share the direct capture and cleanup fault schedule.
direct-captured-managed: java-build dotnet-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py captured --java-packages .cache/bindings/ReleaseSafe/java --dotnet-packages .cache/bindings/ReleaseSafe/dotnet

# Installed C11/C++17 callers own direct definitions independently of the client.
direct-captured-c: c-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py captured --c-packages .cache/bindings/ReleaseSafe/c

# Installed Erlang/Elixir callers retain independent direct cuts through recovery.
direct-captured-beam: beam-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py captured --beam-packages .cache/bindings/ReleaseSafe/beam

# Every installed language resolves, seals and reads the same retained Table query.
direct-captured-all: python-build node-build ruby-build rust-build c-build java-build dotnet-build beam-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py captured --python-packages .cache/bindings/ReleaseSafe/wheels --ruby-packages .cache/bindings/ReleaseSafe/ruby --node-packages .cache/bindings/ReleaseSafe/node --rust-packages .cache/bindings/ReleaseSafe/rust --c-packages .cache/bindings/ReleaseSafe/c --java-packages .cache/bindings/ReleaseSafe/java --dotnet-packages .cache/bindings/ReleaseSafe/dotnet --beam-packages .cache/bindings/ReleaseSafe/beam

# Installed Python sync/async unified query APIs, shared fixtures and exact retry.
unified-python source="kv": python-build
    mypy --config-file sdks/python/transit-station/pyproject.toml sdks/python/transit-client/transit_client sdks/python/transit-station/transit_station examples/station-sdk/python/transit_sdk_examples
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk python

# Installed TypeScript unified API, runtime schemas, Arrow and signed recovery.
unified-node source="table": node-build
    cd sdks/ts/transit-station-sdk && vp check
    vp exec --filter @transit/station tsc --noEmit
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk node

# Installed Ruby unified API with immutable values and joined query ownership.
unified-ruby source="kv": ruby-build
    ruby -c sdks/ruby/transit-station/lib/transit/station/unified.rb
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk ruby

# Installed Rust unified API, exclusive borrows, Arrow and signed recovery.
unified-rust source="table": rust-build
    cargo fmt --manifest-path sdks/rust/transit-station-sdk/Cargo.toml --check
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk rust

# Installed C11 and C++17 unified-query callers; each runs the signed schedule.
unified-c source="kv": c-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk c
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk cpp

# Java 21 typed unified-query futures and joined native port.
unified-java source="table": java-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk java

# Owned .NET unified-query tasks through the native client.
unified-dotnet source="kv": dotnet-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk dotnet

# Installed Erlang and Elixir unified state queries with owned port workers.
unified-beam source="table": beam-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk erlang
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified {{source}} --sdk elixir

# All ten installed SDKs against each of the three current source services.
unified-all: python-build node-build ruby-build rust-build c-build java-build dotnet-build beam-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified --sdk python --sdk node --sdk ruby --sdk rust --sdk c --sdk cpp --sdk java --sdk dotnet --sdk erlang --sdk elixir

# Filtering Boolean programs through all ten SDKs and the SQL shell, across all sources.
unified-compound: python-build node-build ruby-build rust-build c-build java-build dotnet-build beam-build
    python3 -B tests/runner/launch.py tests/sdk/domain.py unified --sdk python --sdk node --sdk ruby --sdk rust --sdk c --sdk cpp --sdk java --sdk dotnet --sdk erlang --sdk elixir --compound

# Pure installed query codecs: exact bundle bytes and independently produced Arrow.
unified-codecs: python-build node-build ruby-build rust-build c-build java-build dotnet-build beam-build
    python3 -B tests/runner/launch.py tests/sdk/sdk_unified.py

# Build matching ReleaseSafe wheels and qualify direct lifecycle and retained SQL.
direct-catalog-python:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py python python3 -B bindings/build_python.py .cache/bindings/ReleaseSafe/wheels transit-native-client transit-native-station transit-client transit-station --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-python .cache/bindings/ReleaseSafe/wheels
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior python .cache/bindings/ReleaseSafe/wheels
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture python .cache/bindings/ReleaseSafe/wheels

# Build matching ReleaseSafe packages and qualify the TypeScript direct caller.
direct-catalog-node:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py node python3 -B bindings/build_node.py .cache/bindings/ReleaseSafe/node transit-native-client transit-client transit-native-station transit-station-sdk --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-node .cache/bindings/ReleaseSafe/node
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior node .cache/bindings/ReleaseSafe/node
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture node .cache/bindings/ReleaseSafe/node

# Installed Python sync/async direct catalog and exact saved-operation recovery.
catalog-python: direct-catalog-python
    mypy --config-file sdks/python/transit-station/pyproject.toml sdks/python/transit-client/transit_client sdks/python/transit-station/transit_station

# Installed TypeScript catalog caller with generated runtime checks and saved recovery.
catalog-node: node-check direct-catalog-node

# Build matching ReleaseSafe crates and qualify installed Rust direct recovery.
direct-catalog-rust:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py rust python3 -B bindings/build_rust.py .cache/bindings/ReleaseSafe/rust transit-native-client transit-client transit-native-station transit-station-sdk --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-rust .cache/bindings/ReleaseSafe/rust
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior rust .cache/bindings/ReleaseSafe/rust
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture rust .cache/bindings/ReleaseSafe/rust

# Installed Rust catalog caller with exclusive borrows and saved recovery.
catalog-rust: direct-catalog-rust
    cargo fmt --manifest-path sdks/rust/transit-station-sdk/Cargo.toml --check

# Build matching ReleaseSafe gems and qualify the Ruby direct caller.
direct-catalog-ruby:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py ruby python3 -B bindings/build_ruby.py .cache/bindings/ReleaseSafe/ruby transit-native-client transit-client transit-native-station transit-station --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-ruby .cache/bindings/ReleaseSafe/ruby
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior ruby .cache/bindings/ReleaseSafe/ruby
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture ruby .cache/bindings/ReleaseSafe/ruby

# Installed Ruby catalog caller with immutable values and joined worker ownership.
catalog-ruby: direct-catalog-ruby
    ruby -c sdks/ruby/transit-station/lib/transit/station/catalog_values.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/logical.rb
    ruby -c sdks/ruby/transit-station/lib/transit/station/catalog.rb

# Build matching ReleaseSafe prefixes and qualify both direct C/C++ callers.
direct-catalog-c:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        sdk_prefix=$(python3 -B tasks/c_prefix.py)
        (cd sdks/cpp/transit-station-sdk && zig build check -Doptimize=ReleaseSafe)
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py c python3 -B bindings/build_c.py .cache/bindings/ReleaseSafe/c --native-prefix "$native_prefix" --sdk-prefix "$sdk_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-c .cache/bindings/ReleaseSafe/c
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior c .cache/bindings/ReleaseSafe/c
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture c .cache/bindings/ReleaseSafe/c
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior cpp .cache/bindings/ReleaseSafe/c
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture cpp .cache/bindings/ReleaseSafe/c

# Installed C11/C++17 catalog callers with owned values and saved recovery.
catalog-c: direct-catalog-c

# Build matching ReleaseSafe JARs and qualify Java direct lifecycle recovery.
direct-catalog-java:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py java python3 -B bindings/build_java.py .cache/bindings/ReleaseSafe/java transit-native-client transit-client transit-native-station transit-station-sdk --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-java .cache/bindings/ReleaseSafe/java
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior java .cache/bindings/ReleaseSafe/java
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture java .cache/bindings/ReleaseSafe/java

# Installed Java catalog futures, generated port validation and owned recovery.
catalog-java: direct-catalog-java

# Build matching ReleaseSafe NuGet packages and qualify direct lifecycle recovery.
direct-catalog-dotnet:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py dotnet python3 -B bindings/build_dotnet.py .cache/bindings/ReleaseSafe/dotnet transit-native-client transit-client transit-native-station transit-station-sdk --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-dotnet .cache/bindings/ReleaseSafe/dotnet
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior dotnet .cache/bindings/ReleaseSafe/dotnet
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture dotnet .cache/bindings/ReleaseSafe/dotnet

# Installed .NET catalog tasks, generated ABI validation and joined ownership.
catalog-dotnet: direct-catalog-dotnet

# Build matching ReleaseSafe OTP artifacts and qualify both direct callers.
direct-catalog-beam:
    #!/usr/bin/env bash
    set -euo pipefail
    native_prefix=$(python3 -B upstream/tests/runner/launch.py tests/harness/native_artifacts.py prepare clients --optimize ReleaseSafe)
    if [ "${TRANSIT_SDK_BUILT:-0}" != "1" ]; then
        python3 -B tests/runner/launch.py tests/sdk/package_phase.py beam python3 -B bindings/build_beam.py .cache/bindings/ReleaseSafe/beam transit-native-client transit-client transit-client-elixir transit-native-station transit-station-sdk transit-station-elixir --native-prefix "$native_prefix"
    fi
    python3 -B tests/runner/launch.py tests/sdk/domain.py catalog sdk-beam .cache/bindings/ReleaseSafe/beam
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior erlang .cache/bindings/ReleaseSafe/beam
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture erlang .cache/bindings/ReleaseSafe/beam
    python3 -B tests/runner/launch.py tests/sdk/domain.py behavior elixir .cache/bindings/ReleaseSafe/beam
    python3 -B tests/runner/launch.py tests/sdk/domain.py capture elixir .cache/bindings/ReleaseSafe/beam

# Installed Erlang/Elixir catalog values and joined native-port ownership.
catalog-beam: direct-catalog-beam
    ERL_FLAGS='+S 2:2 +SDcpu 1 +SDio 1' mix format --check-formatted sdks/beam/transit-station-elixir/lib/catalog.ex tests/sdk/consumers/elixir/elixir_catalog_adapter.ex

# Compile and run the public Zig SDK and a separately built application.
zig-test:
    cd sdks/zig && zig build test
    python3 -B tests/runner/launch.py tests/sdk/sdk_zig.py
