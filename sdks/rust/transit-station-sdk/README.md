# transit-station-sdk for Rust

Typed growing-profile Station handlers, KV/Table state, retained sources, durable
calls and original Arrow IPC over the shared Zig implementation. The separate
M9 `transit-station` crate keeps its low-level entry points.

Read the [usage and recovery guide](docs/USAGE.md), the compiled
[counter and query examples](../../../examples/station-sdk/rust/README.md), and
the [Rust design](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/history/sdk/RUST.md). Generated declarations are private;
the independent [raw client](../transit-client/README.md) owns raw operations.
The [HTTP guide](docs/HTTP.md) covers experimental typed request publication,
correlated outcomes and replay readers that borrow their runner exclusively.

Build version-matched `.crate` artifacts with
`nix develop .#bindings --command just bindings::rust-build`. The native dependency
embeds Linux x86_64 and ARM64 libraries; their Nix runtime closure must be available. Registry
publication and other platforms remain unqualified. See the
[native package](../transit-native-station/README.md) for artifact overrides.

Run `nix develop .#bindings --command just bindings::rust-sdk-test` for formatting,
clean external consumers, compiler rejection cases and real authority schedules.
The [test guide](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/README.md) records evidence and limitations.

The [finite RPC guide](docs/GRPC.md) describes pinned descriptor binding, original
message batches, scoped durable calls and owned transcript replay.

The [Document guide](docs/DOCUMENTS.md) covers typed changes, scoped publication
jobs, accepted references and readers with exclusive runner borrows.

The [unified query guide](docs/UNIFIED_QUERY.md) covers explicit v1 sources,
persisted commands, exclusive caller ownership and owned nested Arrow results.

The [catalog guide](docs/CATALOG.md) covers direct typed Table declarations, mutations,
current inspection, explicit retained metadata and original-operation recovery.

The [handler Table guide](docs/TABLES.md) describes owned typed rows, retained
reads and explicit resumable mutation steps.

Handler query failures use a typed callback with the authenticated origin,
correlation, result identity and reason. See
[negative query outcomes](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md#handler-query-failures)
for callback names, write budgets and recovery behavior.
