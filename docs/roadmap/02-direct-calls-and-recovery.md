# 2. Direct calls and original-operation recovery

[SDK roadmap](README.md) · **Status:** In Progress

## Outcome and scope

Declare, inspect, change and read a Table through a public client. After a lost
reply, recover the outcome of that exact change under current rights. Start by
mapping the existing [Catalog callers](../../tests/sdk/direct_sdk_catalog.py)
to the [package and operation inventory](01-language-contracts-and-packages.md).
Extend Zig, Python sync/async and Node as the shared owners become available.

## Design

The upstream [context](https://github.com/spoke-sh/transit/blob/main/packages/zig/transit-data-client/docs/context.md)
owns admission, scope, handle generations and control reserves. Keep endpoint,
trust, realm, principal, role and SQL account explicit. Coordinate native
sequences through that owner. Until cross-process coordination is qualified,
require exclusive principal ownership. SQL tokens, native sequences and direct
operation IDs remain separate. Quarantine only the affected sequence scope.

Ordinary calls should prepare, submit and settle within a deadline through the
same shared operations as explicit save, stage, dispatch, step and observe.
Return a verified outcome or the unresolved original work. A host task only
owns its wait. Never rebuild work with a new token, resolve a renamed object
again, replay SQL or dispatch effects during recovery.

## Delivery checklist

- [ ] Bind bounded active work, pending calls and bytes, with immediate typed
  refusal or finite waits. Preserve fair admission and separate capacity for
  cancel, renewal, observation and close. Bound workers and host queues across
  facets. Allow one borrower per mutable handle and reject stale generations.
- [ ] Expose the [recovery hook](https://github.com/spoke-sh/transit/blob/main/packages/zig/transit-data-client/docs/recovery.md)
  explicitly. Save exact scope, definition, key and prepared bytes before an
  accepting send, then each staging reference before dependent dispatch.
  Protect private records and exclude credentials and payloads from diagnostics.
  Without a store return owned recovery material and explain when recovery ends.
- [ ] Preserve the service outcome and local persistence outcome independently.
  Before dispatch, a failed save sends nothing. After possible acceptance,
  preserve uncertainty. A failed receipt save after verified commitment leaves
  that commitment visible. Retain pending records across expiry and pressure.
- [ ] Stop data admission on close. Join active work before releasing buffers,
  native mappings or children. A cancelled close await leaves a join owner.
  Report unresolved cleanup and keep durable pins and operation evidence.

## Acceptance checklist

- [ ] Against a real authority, lose staging and acceptance replies and kill the
  caller before send, after acceptance and before saving the receipt. Reopen
  under current credentials, inspect or resume only permitted original actions
  and verify at most one change. Test revocation and DROP followed by recreation.
- [ ] Exercise changed content under the same key, wrong scope, oversized or
  corrupt records, duplicate writers, failed sync, disk full and missing status.
  Verify the upstream store's bounded enumeration and original recovery records.
- [ ] Saturate multiple scopes alongside a slow reader. Cancel one waiter, close
  during I/O and verify other principals and controls progress within budget.
  Check for leaked tasks and idle recovery traffic after settlement.

## Delivered scope and evidence

[Earlier KV recovery](https://github.com/spoke-sh/transit/blob/21fa4c15537f98a7bf2a8240b980bf161dc41cb6/docs/history/qualification/sdk.md#bounded-admission-and-direct-kv-recovery--2026-11-01)
covers a specific Zig/Linux profile and records incomplete broader runs.
The [installed schedules](../../tests/sdk/README.md) supply raw and Catalog
starting points. Each new binding still needs its own process-loss checks.
