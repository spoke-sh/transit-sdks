# 3. Bounded SQL results and transactions

[SDK roadmap](README.md) · **Status:** In Progress

## Outcome and scope

Read a finite result larger than memory with bounded working storage. Update
two Tables, including an outbox row, lose the commit reply and observe the
original decision in a replacement session. Start with the shared Zig reader
and transaction controls, then expose them through the independent data bridge
in Python sync/async and Node.

## Design

Use [Transit's SQL executor](https://github.com/spoke-sh/transit/blob/main/packages/zig/transit-sql-client/README.md)
for command kind, authoritative counts, schema, observation basis, fetch
sequencing and terminal evidence. Keep the SQL lease alive through its last
reader and batch. A bounded window limits collection. A verified terminal
distinguishes an empty result from an incomplete prefix or an empty final batch.

Keep SQL Table transactions separate from the
[native transaction participant set](https://github.com/spoke-sh/transit/blob/main/packages/zig/transit-data-client/README.md#shared-transactions).
Both use the [original recovery identity](02-direct-calls-and-recovery.md).
An outbox write records intent. External dispatch has its own authority and
outcome.

## Delivery checklist

- [ ] Offer demand-driven rows or batches with explicit early close and bounded
  copying. Distinguish native borrows and Arrow leases from port-owned copies.
  On advance or close expire the borrow. Retained data must own its bytes or
  hold a charged lease. Never buffer an entire result in a host message.
- [ ] Expose begin, statement, savepoint, rollback, commit, inspect and explicit
  reattachment before adding scoped helpers. Serialize controls on the original
  transaction and preserve each request and checkpoint. Reject unsupported
  isolation, nesting, DDL or participants before hidden work can occur.
- [ ] Expose provisional statements, the eventual decision and cleanup progress
  separately. Preserve application errors alongside unresolved commit, abort
  and cleanup evidence. Never rerun a callback. Close, timeout and session loss
  cannot decide a transaction.

## Acceptance checklist

- [ ] Compare typed commands, metadata and empty, nested and multi-batch reads
  across all representative clients. Verify retained copies after buffer reuse.
  Exercise duplicate fetches, malformed counts, early close, limits, cancellation,
  EOF and missing completion. Never restart a SELECT to fill a partial result.
- [ ] Revoke access after buffering and before disclosure, including metadata,
  repeats, empty batches and terminal counts. Keep control progress available
  while a reader stalls.
- [ ] Demonstrate a common cut, read-your-writes, savepoints, stale reader
  rejection, conflict abort, lost commit reply, cancellation racing commitment
  and failed cleanup. Inspection must leave attachment explicit. Verify the
  original decision and outbox cardinality independently after restart.

## Delivered scope and evidence

The [Zig transaction API](../../sdks/zig/README.md#table-transactions) and
[upstream transaction checks](https://github.com/spoke-sh/transit/blob/21fa4c15537f98a7bf2a8240b980bf161dc41cb6/docs/history/qualification/transactions.md)
supply the starting controls. Existing [relational callers](../../tests/sdk/sdk_relational.py)
do not establish ordinary SQL session or transaction support in other languages.
