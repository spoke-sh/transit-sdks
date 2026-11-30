# Direct Document changes

Declare a causal CRDT or versioned Document in the catalog, then select its
exact partition and Document identity. `prepare_document` prepares a bounded change
offline using the matching shared codec. Its result owns the document ID,
lineage, operation count and payload. The application retains the original
mutation for recovery. Revision and collection pins bind historical reads to
the selected declaration, merge epoch and accepted state.

Include a Document partition in the actor binding to edit it in a callback.
`turn.change_document` accepts a typed change. Read the Document head before
deleting it. Changes and deletion participate in the decision that commits
the Table, KV, Queue acknowledgement and emitted records.

[Direct catalog operations](catalog.md)

## Publish a retained SELECT

Use `prepare_select` with the declared Queue, SQL, typed parameters and one source.
The source tag selects a Table (`table`), a binary KV prefix (`kv_prefix`) or a
Document revision (`document_revision`). Supply distinct original operation
identities for the job, pin and Queue append. A Document revision also requires
its own release operation.
Save the returned publication before calling `publish_select`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
