# Transit SDKs

The language packages, native distribution builders, and installed-consumer tests for Transit are developed here. Start with the [language index](sdks/README.md) for the public client and Station APIs.

The [SDK roadmap](docs/roadmap/README.md) tracks language APIs, independent packages, original-operation recovery and installed qualification.

## Build from a fresh checkout

On Linux x86_64 or aarch64 with Nix flakes enabled, run the following from this repository.

```sh
nix develop
just prepare
just bindings::python-build
just bindings::feedback python --scope raw
```

Preparation fetches the exact Transit commit in `flake.lock` into `upstream/` and installs the frozen Node workspace. The upstream checkout excludes the language packages, installed SDK consumers and their builders. Zig, C/C++, Python, Node, Go, Rust, Ruby, Java, .NET, Erlang and Elixir toolchains are available in the same shell. `just doctor` prints their versions.

The Python build places wheels in `.cache/bindings/ReleaseSafe/wheels`. The feedback task installs them into a private consumer and verifies signed requests and recovery against a live Transit authority. Use `just --list bindings` for the other language builders and installed suites. `just bindings::zig-test` builds a downstream application from the staged source closure.

For a local mirror, run `python3 -B tasks/prepare.py --source /path/to/transit` before `just prepare`. The prepared checkout must match the selected commit and base version. To test a coordinated change, set `SDK_TRANSIT_REVISION` to its full commit SHA and prepare a fresh checkout. Results identify the SDK and runtime revisions separately.

## Qualification and release

`just ci::checks` verifies version pins, generated bindings, Node contracts and independent test controls. The four installed lanes are defined in [tasks/ci.just](tasks/ci.just).

The [nightly workflow](.github/workflows/nightly.yml) calls this repository's [release workflow](.github/workflows/release.yml) at 08:47 UTC on `main`. A manual run of the nightly wrapper also requests publication on `main`. Dispatch the release workflow directly for an unpublished candidate. Stable publication requires a matching `vMAJOR.MINOR.PATCH` tag on the SDK commit. Never move a published tag or replace its assets.

The release workflow fixes the SDK commit, the Transit revision in `flake.lock` and the original UTC run date. It builds a private test runtime and operation fixture from that Transit source for Linux x86_64 and ARM64. It does not require a successful Transit workflow or access to its Actions artifacts. To target a different runtime, update the Transit input and lock together and qualify that change.

Publication requires SDK CI, loader checks outside Nix, installed tests for all nine package families on both architectures and installation and replacement with the archived Zig application. The [SDK releases](https://github.com/spoke-sh/transit-sdks/releases) contain 18 native language archives, one common Zig source closure, both platform manifests and `SHA256SUMS`. The test runtime and fixture stay private to the build.

Nightly tags use `nightly-YYYYMMDD-g<SDK commit prefix>`. The package versions and embedded loader checks use the locked Transit's release identity for that date. Each platform manifest records the full `sdk_revision`, Transit `source_revision`, contract definition and archive digests. Check both commits and the definition when choosing packages. The runtime and SDK repositories can advance independently.

See the [binding guide](bindings/README.md) for package formats and supported profiles, and the [extraction plan](MIGRATION.md) for the original repository split.
