# 1. Language contracts and independent packages

[SDK roadmap](README.md) · **Status:** In Progress

## Outcome and scope

An application can install just the client, build values offline and use the
available data operations without loading a Station library or starting a runner.
A mixed application can install both packages and share the same types. Start
by recording the existing exports, generated files, examples, loaded libraries
and child processes for each language.

## Design

Use one dataset for a direct Table write, a bounded read, a two-Table outbox
transaction and recovery after a lost commit reply. For each operation record
the local package capability, negotiated server support, current grant, object
and definition, accepted identity, result or progress evidence, bounds and
recovery lifetime. Distinguish pure conversion, authorized preparation, reads,
independent changes, provisional statements, private turn proposals and recorded
effects. Capability discovery never grants access.

Review these proposed interfaces against success, cancellation, failure and
cleanup before freezing public names. Generated wire declarations stay internal.

| Language | Ownership to demonstrate |
| --- | --- |
| Zig | Re-export the exact upstream modules. Keep allocator, I/O, batch borrows and joined destruction explicit. |
| Python | Context managers and iterators for both sync and async use. Keep exact integers and decimal scale. Shield native joins from cancelled awaits. |
| TypeScript on Node | Validate at runtime, use lossless `bigint`, promises and async iteration. Preserve unresolved decisions across `AbortSignal` and close in `finally`. |
| Rust | Exclusive mutable borrows, scoped batches and owned recovery values. Dropped futures leave a join owner. Destruction never commits. |
| Go | Per-call contexts, bounded workers, explicit row close and terminal errors. Keep existing raw and Serving profiles distinct. |
| Erlang and Elixir | Supervised bounded port, monitored request IDs, demand-driven pages and immutable records or structs. Caller death cannot cancel durable work. |
| Ruby | Block-scoped callers with explicit close and exact numeric values. Preserve exceptions alongside cleanup evidence. |
| C and C++ | Generation-checked opaque handles, separately owned diagnostics and explicit buffer release. C++ move-only owners retain unresolved decisions. |
| Java | AutoCloseable readers, exact wide numbers and bounded executors. Interrupted waits retain the native join owner. |
| .NET | Synchronous and asynchronous disposal, bounded scheduling and async iteration. Separate wait cancellation from joined cleanup. |

## Delivery checklist

- [ ] Compare the four journeys in Zig, Python, Node, Rust, Go and BEAM first.
  Review each other affected language before migration. Record unsupported
  operations explicitly and preserve existing raw and Station capabilities.
- [ ] Consume the shared data ABI and bounded port when Transit supplies them.
  Keep raw-only installs lightweight. Share the data context across Catalog,
  query and SQL, leaving behavior dispatch with Station. Keep import and pure
  codecs free of credential discovery, connections and worker startup.
- [ ] For an incompatible change, coordinate one current-v1 cutover. Transit
  replaces the definition and authoritative schemas and fixtures. Regenerate
  [binding resources](../../bindings/README.md), validators and package metadata
  here, migrate every affected SDK and example, and retire superseded data
  exports without forwarding shims. Align exact pins with `VERSION`.

## Acceptance checklist

- [ ] Install real packages outside both checkouts. Inspect build dependencies,
  mapped images and child processes for client-only and mixed installs. Check
  for duplicate native images and mismatched type identities.
- [ ] Exercise full-width integers, decimal coefficient and scale, collation,
  nested bytes, embedded NULs and all five cell states (value, NULL, missing,
  type error and conflict). Reject malformed values and missing or foreign
  definitions before dispatch, including saved attempts. Preserve their bytes.
- [ ] Regenerate without drift and run the [affected installed suites](05-installed-qualification.md).
  A new representative API cannot displace a working adapter in another language.

## Delivered scope and evidence

The [Zig facade](../../sdks/zig/README.md) shares upstream modules. Current
[client and Station packages](../../sdks/README.md) have different coverage.
For example, [Python Catalog](../../sdks/python/transit-station/docs/catalog.md)
still uses a Station package. Repository extraction alone leaves the independent
data installation open.
