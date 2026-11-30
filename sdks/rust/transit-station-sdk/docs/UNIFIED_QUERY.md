# Unified state queries

The public `unified` module exposes v1 KV/Table/accepted Document sources, plans,
explicit finite budgets and owned nested Arrow results. Shared Zig implements
validation, signatures, admission observation and result verification. Rust owns
typed values, allocation and native-worker lifetimes. Importing the crate
performs no work or credential access.

Construct `Source::KV` with versioned key/value `Decoder`s, `Source::Table` with
a direct catalog `Scope`, service audience, branch, namespace, `TableInterpretation` and `Schema`, or `Source::Document` with an accepted reference and
bounded projections with `DecoderColumn` declarations. Query `Type`, `Scalar`
and cell types reuse the shared logical models; `Column` has a descriptor and
explicit nullable/optional flags. `DecoderType` retains the six-scalar KV/Document
profile. The native query owner verifies the full interpretation commitment and current
catalog rights. `Bundle::prepare` validates them and returns canonical owned
bytes. This local operation grants no access and admits no work.

`Predicate::Program(Vec<PredicateInstruction>)` accepts one to 64 owned postfix
instructions. `PredicateInstruction::Atom` wraps `PredicateAtom::All`, `State`
or `Compare`; `Negate`, `Conjunction` and `Disjunction` combine them. The atom
type cannot contain another program. Shared Zig validates stack shape and types
before encoding. Evaluation keeps instruction order, unknown truth and eager
errors. EXPLAIN exposes owned `InspectedPredicate::Program` instructions with
`InspectedAtom` structure and no literals. These host values are not durable
state; preserve the resulting canonical bundle for query recovery.

`Client::open(config, credential, connection, tables)` binds a caller to source/requester
PIDs and resources in one realm. It requires neither activation nor writer
ownership. One owned worker runs native operations on the required stack. Methods
take an exclusive mutable borrow; concurrent access cannot be hidden in an
unbounded executor queue. The API blocks: move the owner into a host blocking
task when integrating with an executor. `close` and drop join native destruction.

Pass `Some(Tables { url, scope, branch, audience })` to configure the direct
endpoint, or `None` for native sources alone. Direct reads share the query
client's caller, credential and role. The Table catalog and native progress
resources can differ within one realm. `lookup_table(namespace, name)` returns an
optional `TableDefinition` with the full schema, exact source identity and observed
frontier. Lookup acquires no pin and starts no query. Compile using its `source`,
then use `definition.capture(executor, operation)` to construct explicit capture
input. A concurrent change can reject that frontier without rebinding saved work.

`compile_sql(&source, name, sql, budgets, parameters)` returns an owned `Bundle`
under the client's exclusive mutable borrow. `parameters` is `Option<&[Scalar]>`:
`None` selects ordinary SQL; `Some(&[])` selects a template without placeholders.
The result owns its bytes independently of the borrowed source and bindings.

The name binds one explicit source. SQL is limited to 1,048,576 UTF-8 bytes and bindings to
65 exact logical atoms, with an unsigned uint64-range atom for LIMIT; no casts, null parameters or
text substitution occur. Compilation checks current source access and budgets
before and after binding and returns no bundle on failure. It takes no snapshot
and submits no query. Use the existing upload workflow for the returned bundle;
recover uncertain work from its original saved bundle and command rather than
rebinding. See the [parameter contract](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/contracts/SQL_PARAMETERS_V1.md).

`inspect_sql(&source, name, sql, budgets)` executes scoped `DESCRIBE name`,
`SHOW TABLES` or `EXPLAIN SELECT ...` through the shared Zig inspection owner.
The owned `Inspection` returns source/schema digests, current resource/policy
revisions and an `InspectionDetails` enum: `Description`, `Tables` or
`Explanation`. Explanation includes ordered `InspectionOperator` values,
`InspectedPredicate` structure without literal values, projection/output columns
and explicit budgets. Wide limits and revisions remain `u64`. Inspection checks
current authorization before and after resolution, creates no snapshot and
admits no query. The Table listing covers only the configured source.

Call `describe` to check current policy and limits. `prepare_next(namespace,
&bundle)` prepares one command; persist `Prepared::data()` before `submit(&prepared)`.
The receipt's input position is admission, not query completion. Observe that
position until committed before preparing again. A rejected observation is a
durable behavior rejection. None from preparation means inspect `status`; it
does not prove a complete result.

Submission borrows the prepared command, leaving its exact token owned by the
caller on both success and failure. `ErrorKind::UnknownOutcome` requires retrying
those identical bytes, including on a replacement client. Never parse/re-encode
them or assign a fresh identity to resolve the old attempt. Cancellation,
retirement and collection each have explicit preparation methods with the same
persistence/submission/observation sequence. Dropping a host wait does not cancel
accepted work.

`page(namespace, cursor.as_ref())` returns one owned IPC segment, exact typed
manifest provenance and optional continuation. `Manifest.cut` is `Cut::Native`
for a KV/Document resource revision or `Cut::Table` for the original direct
interpretation/manifest/WAL commitment. `Manifest.source` distinguishes a native
read version from a direct query worker in `Retention`. Every read rechecks current grants
and lifecycle. Retain a cursor only with its connection/namespace; it grants no
permission. Failure cannot advance the borrowed cursor. None next establishes
verified complete coverage. A page's `decode` uses shared Zig to preserve five
cell states and ordered conflict IDs. The optional pinned Arrow 59.1.0 feature
adds `to_arrow`, retaining the nested state/alternative schema.

Bounds are 25,614 bytes per bundle, eight rows and 128 result columns per batch,
4 KiB per predicate byte literal and 64 KiB per IPC segment. KV sources have two
columns and Document projections remain bounded to eight. Source/output names
are nonempty UTF-8 of at most 255 bytes without NUL. Full-width counters, integers and float bits survive the
foreign representation. Native response conversion rejects unsupported shapes.

`nix develop .#bindings --command just bindings::unified-rust table` builds fresh
source crates and runs the installed codec/recovery schedule. `kv` and `document`
select the other sources. [Evidence](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/README.md) distinguishes
completed runs from planned matrix coverage.

Connections accept an optional selected native role; omission uses the login role.
Local bundle construction produces a description. Call `authorize_bundle` once on the
query client with `Some(Capture { executor, operation, partition, next_lsn })`
before persisting a newly constructed Table bundle or its fingerprint. The executor
is a principal; pin identity and frontier fields use full-width `u64` values.
Native KV/Document descriptions use `None`.
The returned bytes bind the authenticated caller, role, credential epoch, source
owner and requester to the exact query and budget. SQL compilation returns an unsigned description; Tables require explicit
capture authorization. An already authorized Table bundle rejects resealing.

Persist and recover the original bundle bytes unchanged, alongside each prepared
command and receipt. Current authorization is checked again during progress and
result disclosure. Credential or policy changes never justify replacing accepted
work with a newly signed bundle. The complete bundle bound is 25,614 bytes.

`prepare_cleanup(namespace, &original_bundle)` returns a separately authorized
terminal cleanup control under the current credential. Persist, submit and observe
it like other controls. It preserves the original execution proof and source cut
after credential rotation and grants no source scan or query resumption.

## Retained finite query results

Open a `retained::Client` with the signing credential, catalog connection and
registered result URL. Restore the original slot and policy objects into a
`retained::Reference`. Start at `Cursor::default()` and pass the cursor returned
by each verified Arrow page to `prepare_read`. A terminal page includes a total.
A repeat at the terminal cursor checks current access again.

Save `Prepared::save()` before submitting a cancellation. On a lost reply,
`Prepared::restore` and `Client::send` resolve those original signed bytes.

For a retained two-source join, use `prepare_read_pair` with both source
references in their original order and the current cursor. Both references name
the same job slot. Each page, including the terminal count, requires current
read access to both sources.

Each joined page carries the two source commitments in their original order. A
single-source page has no member commitments. To observe the original job,
use `prepare_status` with its source references and send the signed operation.
The service checks current access before returning `running`, `complete`,
`cancelled` or `rejected`.
