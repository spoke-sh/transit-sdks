# Transit and Station bindings

The shared Zig implementation owns signatures, validation, sequencing, framework
transitions and exact recovery. Raw Transit clients and Station SDKs are separate
packages. Host APIs own language types, codecs, scheduling and packaging; generated
wire declarations remain separate from those APIs.

Use the [SDK directory](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md) for the current Python,
TypeScript, Rust, Go, Ruby, C, C++, Java, .NET, Erlang and Elixir packages. Go
provides a raw client; the other non-Zig targets also provide Station adapters. The
[installed examples](../examples/station-sdk/README.md) provide service and requester
programs. All use native v1. The pre-1.0 [versioning policy](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/versioning.md)
requires matching current definitions and hard cutovers.

Go also exposes a separate [Serving process caller](../sdks/go/serving/README.md)
using `nix build .#transit-serving-client`. `bindings::go-check` exercises that
installed executable against a TLS fixture, including private-CA verification,
original-byte replay, scope refusal and cancellation. This is a distinct Nix
closure; portable raw-client/Station release archives do not supply it. The
fixture does not replace a real Serving authority or application qualification.

## Shared boundary

The [client ABI](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-client/docs/bindings.md) provides owned
operations and saved exact requests. The [Station ABI](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-station-bindings/docs/bindings.md)
adds scoped handler turns, bounded state/Table access, durable calls, publication,
Document operations, query results and recorded HTTP/RPC capture. The
[native port](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/apps/transit-station-host/README.md) exposes those same operations
to runtimes that use a child process.

Preparation and dispatch are separate. A mutation's original canonical bytes must
survive an unknown outcome and host replacement. Foreign pointers, cancelled host
tasks and application queues do not change durable authority. Destruction joins
owned work and releases native buffers; read results retain their documented
ownership. See [caller semantics](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/callers.md).

`just bindings::generate` regenerates declarations and embedded schemas from Zig
exports. It also compiles the Node SDK validators and records their deterministic
digests and declarations; the generated JavaScript is an ignored build output.
`just bindings::check` verifies those digests and regenerates the JavaScript.
Node packaging repeats the check and installs the generated functions alongside
the compiled SDK. `just bindings::node-check` compares validation and complete
Ajv error details with the runtime compiler across valid and malformed fixtures. No legacy generic handler package,
compatibility alias or alternative protocol profile is installed.

## Source ownership

Language APIs and native distribution manifests live in [sdks/](../sdks/README.md).
Shared Zig implementation and generated ABI owners stay in `packages/zig/`;
this directory owns generation and packaging tools. The Zig SDK exports those
shared modules directly. No runtime package imports the SDK tree.

## Build and verification

Enter `nix develop .#bindings` for the locked language tools. These packages target
Linux x86_64 and ARM64 and are built from this checkout. Ordinary development builders
retain their selected native prefix's linkage. `just bindings::release-build DIR`
builds a separate ReleaseSafe, baseline-CPU native prefix for glibc 2.28 and newer,
rewrites dynamic ELF search paths to `$ORIGIN` / `$ORIGIN/../lib` while keeping
static ELF fixtures (`tests/native-client-fixture`) untouched after segment and
symbol-version checks, verifies its loader and dependency closure, and packages
each language through the same owning builders. Those artifacts do not require Nix at runtime.
`just bindings::release-test DIR RUNTIME` executes the installed raw-client and
available Station schedules against the selected runtime. C covers C/C++ and
BEAM covers Erlang/Elixir; Go provides the raw client only.
Rust qualification builds remain locked and offline. For a fresh Cargo cache,
first run `cargo fetch --locked --manifest-path PATH` for the
[client](../sdks/rust/transit-client/Cargo.toml),
[Station](../sdks/rust/transit-station-sdk/Cargo.toml) and
[example](../examples/station-sdk/rust/Cargo.toml) manifests. Release CI performs
this preparation before starting the installed consumers.

The [distribution workflow](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/distribution.md) attaches
language package archives and a Zig source dependency closure to GitHub Releases.
It does not publish to language registries. `sdk-manifest.json` records the
source/definition, pinned compiler, platform and each packaged file's checksum.

The Python wheel, Node tarball, Ruby gem, Java JAR, .NET NuGet, Rust crate, Go, BEAM OTP and C/C++ archive builders require `--native-prefix PATH`
to package libraries and hosts from an explicitly selected Zig install prefix. For example,
`python3 -B bindings/build_python.py /tmp/transit-wheels --native-prefix /tmp/transit-native`
uses that prefix's `lib/` and `bin/` artifacts; all must come from the same source
definition and build. The task module resolves immutable native outputs through
the [Zig fixture graph](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/build/README.md) and records their source, profile,
compiler, target, definition and hashes under `upstream/.cache/native-artifacts/`.
Debug and ReleaseSafe package directories are separate under
`.cache/bindings/<profile>/`. Each recipe explicitly selects the authority and
client profiles; installed consumer schedules retain their existing profiles.
The package directories are generated outputs, not cached test results.

Hosted SDK lanes download portable native publications built once per family and
profile by the same workflow. `CI_NATIVE_BUNDLE_DIR` explicitly selects these
inputs. Every resolver invocation verifies the native source closure, pinned
compiler, Linux 5.10 kernel floor, pinned Nix glibc/loader and OpenSSL runtime path,
baseline CPU, optimization profile, shared definition and
all file hashes. Missing or mismatched publications fail; they never silently
fall back to compilation. C/C++ wrappers still build through their owning graph
with the matching portable target. Direct catalog checks also receive the verified
ReleaseSafe authority explicitly, avoiding another node compilation in each SDK
lane; their scenario-specific native probe still builds from current source. Local commands use Zig's normal cache unless
this input is explicitly supplied; clean qualification removes it. Each SDK still
installs its packages and starts fresh private services for every schedule.

C/C++ packaging also requires `--sdk-prefix PATH`. The binding
[build graph](build.zig) composes the public C SDKs and real C/C++ examples into
one immutable prefix, retaining their own manifests and dependencies. It does
not install into package-local `zig-out` directories. Packaging rejects mismatched
native/SDK optimization, target, CPU, compiler and contract definitions. Existing
C++ package checks and every installed consumer scenario still execute.

| Task | Work |
| --- | --- |
| `just bindings::zig-test` | Shared module identity and isolated real Zig application build |
| `just bindings::build` | Resolve and record the immutable ReleaseSafe client fixture set |
| `just bindings::native` | Native/port parity, scoped turns, exact recovery, query capture and checkpoint/tail materialization |
| `just bindings::python-test` | Strict Python APIs and clean installed wheel consumers |
| `just bindings::node-sdk-test` | TypeScript checks and installed Node consumers |
| `just bindings::rust-sdk-test` | Locked crates, ownership and installed Rust consumers |
| `just bindings::go-build` | Go module and matching explicit native installation archives |
| `just bindings::go-check` | Go formatting, vetting, race detection and strict cgo pointer checks |
| `just bindings::go-sdk-test` | Installed Go raw-client and example recovery against a disk-backed authority |
| `just bindings::ruby-sdk-test` | Gems, block/thread ownership and port consumers |
| `just bindings::c-sdk-test` | Installed C11/C++17 APIs and example executables |
| `just bindings::java-sdk-test` | JARs, typed futures and joined port consumers |
| `just bindings::dotnet-sdk-test` | NuGet artifacts and owned task consumers |
| `just bindings::beam-sdk-test` | Installed Erlang/Elixir applications and port ownership |
| `just bindings::sdk-interop` | Installed language service/requester pairs |
| `just bindings::unified-all` | Current query callers over KV, Table and Document sources |
| `just bindings::test` | Native and installed SDK schedules plus interoperability |

The [Nix tools](../nix/bindings-tools.nix) own language versions and dependencies.
The [proof ledger](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/history/qualification/README.md) records executed combinations and limits;
a task's presence does not establish that it passed for the current revision.

## Go source builds

Use the pinned Go toolchain from the bindings shell:

```sh
nix develop .#bindings
just bindings::go-sdk-test
```

The task builds the Go module and explicit native installation archives under
`.cache/bindings/ReleaseSafe/go/`, checks formatting, runs `go vet` and race tests with
`GOEXPERIMENT=cgocheck2`, and runs the real-authority recovery schedule from an
installed consumer outside the checkout. It also builds and runs the actual
[Go example](../examples/go-client/README.md). A foreign-definition build and a
build with cgo disabled must reject native open. `GOTOOLCHAIN=local` prevents an
implicit compiler download; the module has no external Go dependencies.

For packaging alone, use `just bindings::go-build`. The underlying builder
accepts `--native-prefix PATH` to use an explicitly selected Zig installation.
The module's generated C header, function signatures and constants participate
in `just bindings::generate` and `just bindings::check`. Follow the
[Go installation guide](../sdks/go/README.md) to consume the extracted artifacts.
