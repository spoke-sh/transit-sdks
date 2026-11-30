# Direct catalog lifecycle

The `catalog` API exposes direct Table definitions, row changes, current inspection
and explicit snapshot retention through the shared Zig caller. SQL compilation
and typed preparation freeze work without reserving a name or accepting a change.

```ts
import { Credential, ResourceRef } from "@transit/client";
import { catalog } from "@transit/station";

const scope = new catalog.Scope(new ResourceRef(realm, resource), catalogId);
const connection = new catalog.Connection(scope, audience, 1n, selectedRole);
const credential = new Credential(realm, principal, seedFile);
const client = await catalog.Client.open(
  { url, profile: "native_v1", serviceUrl },
  credential,
  connection,
);
try {
  const work = await client.compileSql(
    "CREATE TABLE people (id BIGINT PRIMARY KEY, name UTF8)",
    new catalog.Identity(operationId, 1),
    { createObject: objectId },
  );
  await saveDurably("intent", work.saved.save());
  const proposed = await client.preview(work.intent);
  inspectPreview(proposed);
  const reference = await client.stage(work.intent);
  await saveDurably("reference", reference.save());
  let observed = await client.admit(reference);
  while (observed.state === "admitted") {
    observed = await client.execute(reference, 32);
  }
  inspectOutcome(observed);
} finally {
  await client.close();
}
```

Staging, admission and completion are separate. The application supplies distinct
operation IDs, saves original recovery values and chooses continuation budgets.
A committed Table operation reports its resulting definition, accepted position
and exact `matched`, `affected` and `liveRows` counts. Conditional name assertions
report a catalog position with `unchanged`, `rejected` or `cancelled`; they do not
invent a Table commit.

`Connection` contains scope, service audience, branch and optional selected role;
credentials provide the principal. There is no actor PID. Catalog, branch, object,
operation, definition, data-position and row-count values use `bigint`. Native
realm/resource/principal/namespace counters remain validated safe integers. The
optional `serviceUrl` defaults to `url`; both endpoints are at most 2048 UTF-8
bytes and exclude user information, query strings and fragments. `timeoutMs`
defaults to 5000 and accepts 1–60000. Creation checks the matching definition and
capabilities; it grants no rights and initializes no catalog.

## Schemas and exact work

`Schema(objectId, revision, nextColumn, columns, primaryKey)` owns one to 128 typed
columns with stable IDs. Columns carry independent logical descriptors, physical
encoding and collation, nullability, optional defaults and character bounds.
Nested values use the [logical value API](logical.md). Returned schemas require
physical descriptors explicitly; missing fields never acquire defaults.

`Column.semantics` accepts decimal `rounding`, a vector `metric`, pinned
`timezone` rules and reserved `spatial` metadata. Timezone rules own the version
label, digest, zone name and actual TZif bytes. Returned schemas preserve these
fields, and changing them requires the owner's physical rewrite lifecycle.
An absent `physical.semantics` preserves existing rules; `{}` explicitly clears
them. Range/multirange descriptors carry a `subtype`; vector descriptors carry
`dimensions` and `element`. Vector cells hold exact little-endian `Uint8Array`
bytes with no per-element cell tags. Shared Zig validation owns canonical ranges,
finite vector elements and valid type/metric combinations.

`prepare(name, identity, action)` supports `create`, `alter`, `rename`, `drop` and
`mutate`. Existing-object actions require the complete `Metadata.basis` returned
by `lookup(name, namespace)`. `Basis.save()` preserves the connection, namespace,
name and stored interpretation, so old work cannot redirect to a same-named
replacement. `alter` supports adding, dropping and renaming columns, changing
defaults, nullability, logical types and physical descriptors.

`mutate` contains `insert`, `update`, `delete` or `truncate`, plus `ingestion: "point" | "bulk"`.
Assignments address stable column IDs with a typed cell or `"default"`. Inserts
contain one to 1024 rows with at most 128 assignments each; UPDATE/DELETE accept
at most 64 postfix predicate instructions. An absent predicate selects all rows.
SQL compilation accepts optional `dialect: "transit" | "mysql"`, `ingestion` and
`createObject`. Native owners validate supported types, collation semantics,
constraints, current authority and atomic publication.

Schema and mutation encoding charge fragments before constructing further
logical values. Complete saved work and action frames obey generated
`catalog_intent_bytes` and `catalog_action_bytes` bounds. Bulk requests can exceed
an actor frame. See the [Table reference](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/tables.md)
for the executable storage and codec profiles.

## Recovery and retained reads

Save `SavedIntent.save()` before staging. `SavedIntent.restore(text)` and
`load(saved)` restore original local work without recompilation. Save
`Reference.save()` before admission; `Reference.restore(text)` supplies the exact
binding for `inspect`, `execute` and `cancel`, including after DROP/name reuse.
`preview` has no staging or acceptance side effects. `forget` releases only the
local selection, and destroying the caller never cancels accepted work.

`catalog.Uncertain.recovery` retains the typed saved intent, reference, snapshot
acquisition or snapshot. A malformed success response after mutation also
preserves uncertainty. Inspect or retry the original operation; a new compilation
would create different work. The wrapper supplies no implicit retry or polling.

`describe`, `namespace`, `namespaces`, `tables` and `lookup` observe current
authorized metadata. Directory pages contain at most eight entries. Continue with
the returned saved `Cursor`, including an empty page with a continuation. Its
connection, selection and original catalog position remain fixed; a changed cut
rejects. Table pages explicitly have `independent` consistency. Metadata exposes
the prepared basis, schema, position, logical row-change position and row count.

`prepareSnapshot(source, operation)` freezes the source's basis and exact position.
Save the `SnapshotAcquisition` before `acquireSnapshot`. After uncertainty,
`snapshotStatus(acquisition.owner)` resolves its original owner. Current Table
fields in that status are distinct from the retained cut. `snapshotMetadata`
returns the original definition, schema, accepted position and row count under
current rights, including after logical retirement and name reuse.

Save each acquired `Snapshot` and an explicit cleanup decision.
`releaseSnapshot(snapshot)` addresses its original owner and content; uncertainty
requires status inspection or exact retry. Local client/query closure leaves
these durable snapshots intact. Release does not establish physical reclamation
or authorize expiry. [Interactive relational queries](relational.md) consume
explicit saved sources through the same retention boundary.

Each client owns one host, allows one active operation and joins work on close.
Saved values and returned data outlive the host. Runtime generated validation and
exact response-binding checks protect the public typed boundary. The
[shared caller contract](https://github.com/spoke-sh/transit/blob/42de95cb5924c416b15bf9e5d5bd55ab8aed681a/packages/zig/transit-station-bindings/docs/catalog.md)
owns authority and failure semantics; the [proof ledger](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/history/qualification/README.md)
distinguishes installed execution from decoder tests. Namespace administration, policy preparation and dependency changes have their
own host actions. Named Documents use the partitioned Document declaration and
its saved admission and publication receipts.

## Historical catalogs

Historical catalogs retain a selected set of Table names, definitions and data
cuts. The shared owner checks current rights on every call. A selection is not a
retention pin; only a `published` acquisition supplies a usable snapshot.

```typescript
const key = client.prepareHistoryKey(accountBytes, tokenBytes);
let selected = client.prepareHistorySelection(operation);
const step = client.prepareHistoryStep(selected, namespace, "events");
await save(step.save());
selected = await client.selectHistory(step);
const request = client.prepareHistoryAcquisition(selected, key, namespace);
await save(request.save());
const status = await client.acquireHistory(request);
// Persist key and inspect/advance explicitly until status.phase is "published".
```

Add further names with successive saved selection steps before acquisition.
Each `advanceHistory(key)` performs bounded work; there is no automatic polling.
`inspectHistory(key)` observes the original operation, while `abandonHistory(key)`
closes an unfinished acquisition. After publication, `releaseHistory(key)` and
further explicit advances release its source pins. `prepareHistoryControl` creates a savable `HistoryControl` with the
exact advance/abandon/release command for `resumeHistoryControl`. These operations
may report an intermediate phase; a successful call does not imply completion.

`Uncertain.recovery` retains the original `HistorySelectionStep`,
`HistoryAcquisition` or `HistoryControl`. Save/restore preserves its account,
token, operation, connection, selected directory and common-cut evidence. A lost
selection reply establishes neither acceptance nor retained coverage. Explicitly
retrying that step resolves the requested name again; acquisition itself always
uses the saved directory. Read failures establish no mutation outcome.

`prepareCommonHistoryAcquisition` accepts the original transaction key, its exact
acquired catalog directory and `HistoryCommonCut`. The shared owner verifies
membership and transfers the retained cuts to independent history pins. This
method does not acquire a new transaction or infer a common cut from unrelated
sources. Save the resulting acquisition before dispatch.

A published `status.basis` reports its definition, original owner, branch,
catalog and source roots, full-width source count, and `single_partition`,
`independent` or `common_transaction` consistency. Save its opaque
`HistoricalSnapshot` independently of the host. Use `historicalNamespace`,
`historicalLookup`, `historicalTables` and `historicalSource` to inspect the old
names, definitions, schema, accepted positions and row counts. Source inspection
is metadata only; rows use the shared SQL result lifecycle and the
[SQL snapshot selector](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sql.md).

Pages contain at most eight entries. Continue with `HistoryCursor`, including
empty pages that still have a continuation. A cursor remains bound to its
snapshot, namespace and retained directory; a page is not complete coverage of
the catalog. Metadata returns owned values, and all wide identities use `bigint`.
Closing the client does not abandon acquisitions or release published history.

## Historical interpretation coverage

`historicalCoverage(snapshot, objectId, kind = "definitions", cursor)` returns one physical schema generation or, with
`kind="locations"`, at most eight row placements. Definition coverage needs
metadata rights; locations need SELECT. The result preserves the original
catalog/source identity, logical declaration, accepted frontier and full-width
counts. Continuations can be saved and restored as `HistoryCoverageCursor` and
reject a different snapshot, object or coverage kind. Each call owns its copied
evidence; it creates no retention and performs no cleanup.

Consume pages within an explicit caller budget. A nonempty continuation means
partial traversal; exhaustion establishes directory coverage only, not payload
availability or completed query execution. Current authorization and snapshot
release are checked on every request.

`logical.Field.maxCharacters` is an optional number. A declared limit is a positive
32-bit integer and requires a UTF-8 field. It counts Unicode scalar values, not
bytes or UTF-16 code units. Nested fields, table-source row types and query
result columns preserve the constraint. Wire descriptors require
`max_characters`, using `null` for an unbounded field; missing or invalid
metadata is rejected. Local descriptor codecs validate this metadata; shared
Zig owns validation of values against the declared schema.

## Document declarations

`prepareDocument(name, identity, change)` freezes a `DocumentChange`. The
create variant takes a schema, owner role, `DocumentPolicy` and `DocumentLimits`.
Alter, rename and drop bind the exact interpretation from `lookupDocument`.
Persist `DocumentOriginal.save()` before admission. The saved value can be
restored with `DocumentOriginal.restore(text)` after reconnecting.

`previewDocument(original)` checks the proposed declaration.
`documentOperation(original, "admit")` submits it. Advance the same original
with `"execute"` and a bounded step count until its phase is terminal. A
completed creation includes the initialized partition count. `"inspect"`
returns the recorded original result across rename and retirement. Current
lookup returns the active name and schema.

`prepareDocumentChange(document, mergeEpoch, baseRevision, change)` compiles a
causal map edit or an ordered tree on the shared native boundary. Its owned
result contains the Document ID, exact lineage, operation count and canonical
payload. A Station callback can stage that result with `writeDocument`, joining
it to the same input ACK and output decision.

For standalone writes, call `bindDocumentMutation(declaration, partition, operation,
prepared)` and save the returned original before `documentMutation(original)`.
Restore it with `DocumentMutation.restore`. Pass `true` as the second argument
to inspect its receipt. A recovering result reports a bounded partition step.
The accepted result includes the revision, state commitment and log position.

`prepareDocumentRevision` binds a Document, revision, operation and read budgets.
Save the returned operation before passing it to `documentRevision`. An acquired
pin can be saved with `save()` and reopened with `DocumentRevisionPin.restore`.
`acceptedDocumentChange(pin)` returns the original mutation and bytes or an
epoch checkpoint. Reads can report bounded partition recovery. Inspect
`documentRevision(original, true)` after a lost acquisition or release reply.

To merge ordered revisions, prepare a change with `kind: "merge"`, a pin for the
expected head and pins for the common base, left and right revisions. Submit its
bound mutation and retain the original for recovery. To close a pin, submit
`prepareDocumentRevisionRelease(pin, operation)` through `documentRevision`.
For a causal Document, `resynchronizeDocument` returns its current head and the
selected replica's recorded predecessor, including its accepting principal.
