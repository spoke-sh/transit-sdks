# 4. KV, Streams, Queues and Documents

[SDK roadmap](README.md) · **Status:** Planned

## Outcome and scope

Expose each qualified kind through the [same client and recovery store](02-direct-calls-and-recovery.md).
Start each adapter when its upstream operation, recovery evidence and ABI are
available. A storage implementation or generated type alone cannot enable it.

## Design

[Transit M6](https://github.com/spoke-sh/transit/blob/main/docs/roadmap/06-streams-queues-and-durable-runtime.md)
owns direct KV and log operations, mixed participation and the Station cutover.
[Transit M7](https://github.com/spoke-sh/transit/blob/main/docs/roadmap/07-document-storage-and-station-decoupling.md)
owns direct Document acceptance, dispatch and transaction participation.
Keep existing qualified APIs until the coordinated migration. Gate each
participant independently of standalone access.

## Delivery checklist

- [ ] **KV** — Declare and resolve an object, mutate, read, pin and release.
  Recover original mutations, preserve missing versus NULL and exercise values
  larger than a turn permits. An association grants no access.
- [ ] **Stream** — Produce, wait, consume a finite retained range, release the
  read and explicitly commit the original offset under the fenced assignment.
  Reading or closing an iterator never advances a checkpoint.
- [ ] **Queue** — Enqueue, wait, recover the original claim, read payload pages
  and release them. Keep ACK, NACK and extension explicit on the exact lease.
  Distinguish timeout from an accepted empty claim and payload release from NACK.
- [ ] **Document** — Declare, apply a causal change, observe the accepted
  revision and read it with conflicts and missing values intact. Keep private
  candidate staging distinct from acceptance. Migrate existing callers with M7.
- [ ] **Mixed work** — Through [transaction controls](03-results-and-transactions.md),
  compose qualified input settlement, state mutation and output in one decision.
  Add paired transfers and Document participants only after upstream qualification.

## Acceptance checklist

- [ ] Run each journey through installed Zig, Python sync/async and Node clients.
  Check bounded reads, caller replacement, lost replies, current revocation,
  original receipts, stale assignments and lease fencing. Keep control work
  responsive during parked waits.
- [ ] Reject unsupported combinations explicitly. Verify no partial input, state
  or output change after abort and exactly the recorded changes after commitment.
  Preserve existing Station behavior and all affected language cases at cutover.

## Delivered scope and evidence

The [installed scenario catalog](../../tests/sdk/sdk.json) and
[Document consumers](../../tests/sdk/sdk_document_runner.py) identify existing
coverage to preserve. None closes the planned direct matrix. Continuous
subscriptions, automatic scheduling, richer Document formats and standalone
effects retain their separate Transit owners.
