# Transit .NET Station SDK

Version 0.0.1 adds typed synchronous `IHandler<T>` callbacks, scoped KV/Table
helpers, bounded `Task` runner operations and owned query IPC over the shared
Zig implementation. The independent [raw client](../transit-client/README.md)
owns the shared worker/packaging helpers; it does not depend on Station. Generated
ABI delegates and contract resources remain separate from public types.

The public runner is qualified under [Language SDKs](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md) through
`just bindings::dotnet-sdk-test`: clean NuGet consumers, all mutation gates, exact
host-loss recovery, cancellation/join, retained Tables and original query IPC.
Build from `nix develop .#bindings` with `just bindings::dotnet-build`. The package targets .NET 8/Linux x86_64 and ARM64 and
uses exact `Transit.Client` and `Transit.Native.Station` 0.0.1 dependencies.
Native artifacts require the pinned Nix closure. Registry publication and foreign
Substrate worker images remain outside qualification.

The [usage guide](docs/USAGE.md) covers installation, typed state, recovery,
cleanup, queries and migration from the M9 adapter. Installed
[examples](../../../examples/station-sdk/dotnet/README.md) provide both roles.
M15's [HTTP guide](docs/HTTP.md) covers immutable requests, typed outcomes,
scoped upload/calls and owned asynchronous capture readers.

Handlers use `Initialize`, `OnMessage`, `OnControl` and `OnResult`; the runner owns
native preparation/finish and gated dispatch. Explicit `Recovery.FreshOwnership`
or `Recovery.PersistBeforeDispatch` governs host-loss recovery. Hook failure retains
exact pending bytes and known receipts for `ReconcileAsync`. Callbacks run on the
owned 8 MiB native worker and must be synchronous; `async void` handler and
persistence callbacks are rejected before startup. Returning from a callback
does not prove commitment. Local cancellation/stop does not cancel durable work.

`Key<T>` carries a bounded versioned codec. [Handler Tables](docs/TABLES.md) discover
general `Catalog.Schema` definitions and return owned logical rows. Turn-derived helpers reject
wrong-thread, reentrant and expired access. Read errors poison the private turn.
Retained-source identities need explicit durable retain/release operations.
Queries expose complete metadata and copied original Arrow IPC; no optional .NET
Arrow adapter is selected. Use explicit asynchronous disposal and retain shutdown
evidence; managed tasks and object fields are not durable state.

M16 adds [finite RPC calls and captured replay](docs/GRPC.md), including local
descriptor binding, binary metadata and observed status zero.

M17 adds [immutable Document changes and asynchronous accepted-state reads](docs/DOCUMENTS.md)
with scoped jobs, full-width identities and joined cancellation/disposal.

M18 adds [typed unified state queries](docs/UNIFIED_QUERY.md), with owned nested
Arrow values, current source checks and explicit signed retry tokens.

[General Table callers](docs/CATALOG.md) expose arbitrary typed schemas, finite
mutations, ALTER/DROP, accepted schema history and exact saved-intent recovery
through the shared native ABI and an owned asynchronous worker.

The [logical value guide](docs/LOGICAL.md) covers owned recursive descriptors,
exact wide numbers, distinct cell states and bounded neutral codecs.


Handler query failures use a typed callback with the authenticated origin,
correlation, result identity and reason. See
[negative query outcomes](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md#handler-query-failures)
for callback names, write budgets and recovery behavior.
