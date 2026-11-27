# Transit SDKs

The language packages, native distribution builders, and installed-consumer tests for Transit are developed here. Start with the [language index](sdks/README.md) for the public client and Station APIs.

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

`just ci::checks` verifies version pins, generated bindings, Node contracts and independent test controls. The four installed lanes are defined in [tasks/ci.just](tasks/ci.just). The [release workflow](.github/workflows/release.yml) consumes an exact runtime release identity and its built artifacts from the calling workflow. Both Linux architectures qualify portable packages and the archived Zig application before the runtime publisher assembles them.

See the [binding guide](bindings/README.md) for package formats and supported profiles, and the [extraction plan](MIGRATION.md) for the cross-repository handoff and cutover gates.
