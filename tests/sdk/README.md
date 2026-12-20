# Installed SDK checks

These checks exercise public client and Station SDKs through installed packages,
native ABI/port adapters and language interoperability. Package unit tests remain
beside their implementation in [sdks/](../../sdks/README.md).

| Boundary | Owner |
| --- | --- |
| Scenario definitions and independent signing/codec inputs | [Scenario catalog](sdk.json), [observations](sdk_scenarios.py), [operations](sdk-operations-v1.json), [codecs](sdk-codecs-v1.json), [Table work](sdk-table-work-v1.json) |
| Raw clients and incompatible native definitions | [Shared schedule](sdk_raw_client.py), [ABI](client_abi.py), [recovery](client_abi_growing.py), [port host](client_host.py) |
| Station callbacks, saved work and lifetime ownership | [Station schedule](sdk_station_runner.py), [native growth](station_growing_abi.py), [query failures](sdk_query_failures.py) |
| Installed language programs and their builders | [Consumer directory](consumers/README.md) |
| Installed SDK performance | [Catalog/Query matrix and verified timing reports](../performance/sdk/README.md) |
| Focused installed feedback | [feedback.py](feedback.py), [failure/isolation controls](test_feedback.py), `just bindings::feedback LANGUAGE --scope raw` |
| Shared schedules' explicit language dispatch | [Consumer registry](consumer_registry.py) |
| Query and direct catalog callers | [Unified consumers](sdk_unified.py), [catalog consumers](direct_sdk_catalog.py), [relational consumers](sdk_relational.py) |
| HTTP/gRPC effects and Documents | [Exchange schedule](sdk_exchange_runner.py), [gRPC entry point](sdk_grpc_runner.py), [Document entry point](sdk_document_runner.py) |
| Cross-language requests and real example binaries | [Interoperability ring](sdk_public_interop.py), [Zig consumer](sdk_zig.py) |
| Packaging and runtime source separation | [Binding declarations](binding_schema_types.py), [build scripts](../../bindings/README.md) |

Enter `nix develop .#bindings`. The [binding task module](../../tasks/bindings.just)
owns package preparation, language checks, installed consumers and interop;
[execution inventory](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/runner/suite.json) records required CI coverage and
nested execution. Run repository drivers through
`python3 -B tests/runner/launch.py tests/sdk/DRIVER.py`; their task recipes supply
matching native binaries and package directories. Copied programs run directly
inside their private installed environments.

For a focused edit loop, run `just bindings::feedback rust` in the bindings shell.
The default `raw` scope packages the language and runs its installed raw-client
schedule, including native-definition rejection and recovery. Use `--scope station`
for Station, `--scope catalog` for direct catalog callers, or `--scope full` for
the owning language suite. Go supports `raw` and `full`. The command uses current
Zig outputs, records scope and phase costs automatically, and propagates failures.
A focused pass establishes only that boundary; CI still owns the full selected
language suite and shared consumers. Warm native preparation is required for the
three-minute local feedback target; a cold build is measured separately.

Native inputs come from [immutable fixture sets](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/harness/README.md), with
separate Debug and ReleaseSafe package directories. The query-failure driver
requires both a client `--native-prefix` and an explicit `--node`; the Rust
lifetime driver requires explicit node, CLI, library and installed artifacts.
Neither driver infers these inputs from the last contents of `zig-out/`.

C/C++ installations compile an HTTP, gRPC or Document peer when that installation
first invokes it. Each peer still compiles against private installed headers and
libraries; unrelated schedules do not compile unused peers. Station/header and
incompatible-native checks remain in each installation. Preparation and peer
compilation have separate automatic phase records.

The Rust installed suite builds its core, Arrow and example programs once before
running Station, HTTP and gRPC schedules. Compilation, dependency isolation and
all negative type/lifetime checks still run on every invocation. Each schedule
copies those immutable executables into a fresh private installation; no service,
configuration, durable state or test outcome is reused. The temporary compiled
programs disappear when the invocation finishes.

Rust raw-client and Station consumer builds disable Cargo incremental caches in
their disposable projects. Embedded native-library constants otherwise duplicate
large byte arrays across compilation caches. Debug compilation, core/Arrow
feature coverage, installed example binaries and negative type checks remain
enabled; this setting changes no distributed SDK or native library.

`just ci::checks` compares the signed operation fixtures byte for byte with
the prepared Transit checkout. `just bindings::native` also exercises both
vectors against the built client library before running Station. Each must
round-trip exactly. A new unsigned draft can use the current definition by
default. A retired definition fails preparation. Import requires the current
definition on both the saved envelope and its signed body. To isolate that check, run
`python3 -B tests/runner/launch.py tests/sdk/client_abi_growing.py /absolute/path/to/libtransit_client.so`
with the library from the same build.

Query/storage and interface fixtures own their semantic assertions. The SDK
installers expose those same schedules to language callers; a codec-only check
does not establish live authorization, uncertain-call recovery or disk behavior.
Use [test contribution rules](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/AGENTS.md) and [SDK instructions](AGENTS.md)
before changing these boundaries.

[binding_port_fixture.py](binding_port_fixture.py) is a retained adversarial peer
with no current executable consumer. It does not contribute to the registered
host-boundary proof; any reuse requires current contract and task registration.
## Release artifacts

`release.py` dispatches the existing isolated raw-client and Station consumer
schedules over the portable packages produced by `bindings/release.py`.
`release_zig.py` extracts the public source archive, builds its real application
and reuses the installation/replacement proof against the static runtime.
These focused checks belong to the release workflow; their presence is not
evidence of a passing publication.
