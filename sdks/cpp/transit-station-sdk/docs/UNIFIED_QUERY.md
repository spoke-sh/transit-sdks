# Unified state queries

Include `transit/unified_query.hpp` and use
`transit::sdk::station::unified`. The C++17 API composes the
[public C SDK](../../../c/transit-station/docs/UNIFIED_QUERY.md); source validation,
encoding, signatures and query semantics remain in shared Zig.

```cpp
namespace q = transit::sdk::station::unified;
q::Source source = q::KvSource{
    resource, {'d', 'a', 't', 'a', '/'}, {q::DecoderType::Binary}, {q::DecoderType::UInt64}
};
auto bundle = q::prepare(source, {{1}, All{}, Aggregate::Rows, std::nullopt, std::nullopt},
                         {1000, 100, 1048576});
auto client = q::Client::open(config, credential, connection);
auto capabilities = client.describe(source);
auto command = client.prepare_next(namespace_id, bundle);
```

The surrounding application supplies realm-scoped process/resource refs, the
explicit credential and a durable positive namespace. `Source` is a variant of
`KvSource`, `TableSource` and `DocumentSource`. `Plan` uses ordered projections,
`All`, `IsState`, typed `Compare` or `PredicateProgram`, an optional full-width limit and an explicit
aggregate. `TableSource` owns its direct catalog scope, service audience, branch, namespace,
`TableInterpretation` and full schema. `Column` uses `logical::Type` with
nullable/optional flags. Result projections allow 128 columns and 255-byte UTF-8
names. KV decoders and Document `DecoderColumn` projections retain their six
scalar types and the eight-column Document projection limit. Unsupported decoder
versions, types and paths reject.

`PredicateProgram` owns a vector of one to 64 `PredicateInstruction` values.
Each instruction is either a `PredicateAtom` variant (`All`, `IsState`, `Compare`)
or `PredicateOperator::Negate`, `Conjunction` or `Disjunction`. Two atoms followed
by `Conjunction` express AND. Programs cannot nest. The synchronous C adapter
borrows the plan's owned values through preparation; the returned bundle keeps
its bytes independently. Shared Zig checks the complete program and source types,
evaluates eagerly with null/missing as unknown, and selects only true.

`InspectedProgram` owns the same postfix structure using `InspectedAtom` values
with names/types instead of literals. Its vectors and strings can outlive the
client. The C ABI layout and shared-definition cutover require matching C/C++
headers, SDK libraries and native artifacts; follow the C guide's recovery rules.

`client.compile_sql(source, name, sql, budgets, parameters)` returns a move-only
owned `Bundle`. `parameters` is an optional vector of `Scalar`: omission or
`std::nullopt` selects ordinary SQL; an empty vector selects a template without
placeholders. The result survives the source and binding inputs.

The name binds one explicit source. SQL is limited to 1,048,576 bytes and bindings to
65 exact logical atoms, with an unsigned uint64-range atom for LIMIT; no casts, null parameters or
text substitution occur. Compilation checks current source access and budgets
before and after binding and returns no bundle on failure. It takes no snapshot
and submits no query. Use the existing upload workflow for the returned bundle;
recover uncertain work from its original saved bundle and command rather than
rebinding. See the [parameter contract](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/contracts/SQL_PARAMETERS_V1.md).

`client.inspect_sql(source, name, sql, budgets)` executes scoped `DESCRIBE name`,
`SHOW TABLES` or `EXPLAIN SELECT ...`. Its owned `Inspection` carries source/schema
digests, current resource/policy revisions and a variant of `SourceDescription`,
`TableListing` and `Explanation`. The explanation owns typed operators, predicate
structure without literals, projection/output columns and explicit budgets.
Full-width values use `uint64_t`; results can be copied and outlive the client.
The shared Zig owner checks current authorization before and after resolution,
creates no snapshot and admits no query. The listing covers one configured source.

Persist `command->data()` before `client.submit(*command)`. An
`Error` with `TRANSIT_SDK_UNKNOWN_OUTCOME` leaves the caller-owned token intact;
recover it using `Prepared::recover` and resubmit the identical bytes. Admission,
`observe` disposition and `status` completion are separate. An empty
`prepare_next` result means inspect status, not completed results.

After completion, `page` returns owned IPC, typed columns, manifest evidence and
an optional owned cursor. Manifest evidence includes the retained source head.
`Page::decode` returns owned `logical::Cell` values, preserving missing, null,
type errors, nested values and ordered conflicts. `Scalar` is `logical::Atom`;
use constructors such as `Scalar::signed_integer`, `unsigned_integer` and `utf8`.
Integers preserve their complete 128-bit range. Both pages and decoded values
outlive the client. A local decode checks Arrow shape; only an authorized page
read checks current source availability and result coverage. No Arrow C++
dependency is selected by the core SDK.

Clients, bundles, prepared commands and cursors are move-only. Calls block on the
C SDK's bounded worker. Close/RAII joins work without cancelling the durable
query. Join caller threads before moving/destroying a handle. Use
`prepare_control(Control::Cancel/Retire/Collect, namespace_id)` to explicitly
record lifecycle work, with the same persistence and uncertain-outcome rules.

`just bindings::unified-c` builds installed C11/C++17 consumers, independent nested
Arrow fixtures and the signed service recovery schedule. Source-specific evidence
and remaining deployment work are in the [proof guide](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/README.md).

Connections accept an optional selected native role; omission uses the login role.
Configure the optional direct Table endpoint with its URL, catalog scope, branch
and service audience when opening the query client. It uses the original caller's
credential and selected role. The native query progress resource can differ from
the Table's catalog resource in the same realm.

`lookup_table(namespace, name)` returns the current direct Table source, full schema and exact
partition frontier. A missing visible name returns no definition. Lookup takes no
pin and starts no query. The definition's capture helper combines that frontier
with the executor principal and a caller-chosen pin operation identity. A
concurrent change can make the expected frontier stale before acquisition; saved
work must retain its original source and expected position.

Local preparation and SQL compilation return unsigned descriptions. Call
`authorize_bundle` with the explicit capture before persisting a new Table
bundle or fingerprint. The returned bytes bind the original caller, role,
credential epoch, exact source, executor, pin owner, query route and budgets.
Storage operation, partition and WAL counters retain their full uint64 range;
native principal identities retain the native counter bound. An already signed
Table bundle rejects resealing. KV and Document bundles take no direct capture.

Persist and recover the original bundle bytes unchanged, alongside every prepared
command and receipt. Current authority is checked during progress and result
reads. Credential or policy changes never justify replacing accepted work.

`prepare_cleanup` prepares separate terminal pin cleanup with the current
credential. Persist, submit and observe it like other controls. It preserves the
saved execution proof and cut, including after credential rotation, and grants no
scan or query resumption. The worker commits this proof before remote closure.

Manifest `source_kind` selects the `source` and `cut` unions: Tables use
`source.table_worker` and `cut.table_commitment`; KV/Documents use
`source.native_version` and `cut.native_revision`. A direct Table cut has no
native resource revision. Verified result reads after pin closure still check
current source and result authority.

## Reading a service-managed finite result

Open a requester with its own credential, Catalog connection and result service
URL. The reference contains the original slot bytes and the database, schema
and data object used to authorize each disclosure. Start with a zero-initialized
cursor. Save the signed read or cancellation before sending it. Each page
returns Arrow IPC and a verified cursor. The cumulative row count on a terminal
cursor is the result total. A repeated terminal read returns the same count and
empty bytes. Resend the original signed cancellation after an uncertain outcome.

Include `<transit/retained.hpp>` and use `station::retained::Client`. The client
owns its native worker. Prepared bytes, pages and cursors may outlive it. Sending
returns a variant containing a page or the authoritative cancellation phase.

For a retained two-source join, use `prepare_read_pair` with both source
references in their original order and the current cursor. Both references name
the same job slot. Each page, including the terminal count, requires current
read access to both sources.

Each joined page carries the two source commitments in their original order. A
single-source page has no member commitments. To observe the original job,
use `prepare_status` with its source references and send the signed operation.
The service checks current access before returning `running`, `complete`,
`cancelled` or `rejected`.
