# Zig SDK

The `transit_sdk` package exports the shared Zig caller modules for consumer
applications. It preserves their existing import names and exact type identity;
protocol and framework implementation remains in `packages/zig/`.

## Installation

Use the repository's [pinned Zig compiler](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/nix/README.md) and a prepared
transit-sdks checkout. Run `just prepare` in its Nix development shell, then add a path dependency on its `sdks/zig` directory in your
application's `build.zig.zon`:

```zig
.dependencies = .{
    .transit_sdk = .{ .path = "../transit-sdks/sdks/zig" },
},
```

The complete checkout supplies the shared dependency closure. Alternatively,
extract `transit-sdk-zig-<version>-source.tar.gz` from the matching GitHub Release
and point the dependency at its `sdks/zig` directory. The archive preserves shared
packages, third-party sources and the real work-items application; copying only
`sdks/zig` is insufficient. Use the compiler recorded in `sdk-manifest.json`.
Select the same protocol definition as the running authority.

In `build.zig`, resolve the SDK once and import only the modules your application
uses, with your own target and optimization settings:

```zig
const sdk = b.dependency("transit_sdk", .{ .target = target, .optimize = optimize });
app.root_module.addImport("transit_client", sdk.module("transit_client"));
app.root_module.addImport("transit_station", sdk.module("transit_station"));
```

Existing `@import("transit_client")` and `@import("transit_station")` statements
remain unchanged. Allocators, I/O, credentials, resident bounds and handle
lifetimes stay explicit in the owning APIs.

## Exported modules

| Module | API owner |
| --- | --- |
| `transit_client` | [Signed operations, scoped sessions and exact recovery](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-client/README.md) |
| `transit_protocol` | [Public values and canonical contracts](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-protocol/README.md) |
| `transit_station` | [Behaviors, turns and state helpers](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-station/README.md) |
| `transit_station_document` | [Document callers](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-station-document/README.md) |
| `transit_station_http` | [Recorded HTTP callers](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-station-http/README.md) |
| `transit_station_grpc` | [Recorded RPC callers](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-station-grpc/README.md) |
| `transit_query` | [Query preparation, admission and reads](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-query/README.md) |
| `transit_query_direct` | [Finite direct Table queries, relational sessions and retained history readers](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-query-direct/README.md) |
| `transit_sql_client` | [SQL statement submission, bounded results and transaction attachment](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-sql-client/README.md) |
| `transit_data_client` | [Shared catalog caller with explicit allocator/I/O and owned operation results](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-data-client/README.md) |
| `transit_catalog` | [Catalog declarations and callers](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-catalog/README.md) |
| `transit_fuze` | [Typed query plans and execution](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-fuze/README.md) |
| `transit_station_app` | [Application declarations and installation](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-station-app/README.md) |

The [work-items application](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/examples/work-items/README.md) has a standalone
manifest consuming this SDK. The root example builds use the same SDK modules.
The [caller reference](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/callers.md) defines uncertainty,
current authorization and cancellation across all supported languages.

## Table transactions

Use `transit_data_client.Transaction` through `Context.callTransaction` for typed
begin, acquire, statements, savepoints, inspection and settlement with an explicit
journal. Its original token and operation identities survive connection loss.
`Context.readTransaction` supplies owned private Table point/scan readers and KV
values. Readers bind one exact revision and recheck current rights on every call;
outputs survive reader/context disposal. See [transaction reads](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/packages/zig/transit-data-client/docs/transaction-reads.md)
for lifetimes, page budgets and invalidation. Native embedding hosts use
`Transaction.read` with their existing signed client. Lower-level protocol
operations remain available through `transit_catalog.DirectTransactionClient`.

For SQL, `transit_sql_client.Client` and its `Executor` preserve caller tokens and
provisional completion evidence. Save the transaction handle returned by BEGIN
and use `attachTransaction` after replacing a session. Status inspection alone
does not attach it. COMMIT/ROLLBACK returns the actual decision; a deadline or
cancellation never manufactures abort. See the [transaction reference](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sql/transactions.md)
for the local Table profile and limits.
