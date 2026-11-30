# Direct Document changes

Declare a causal CRDT or versioned Document in the catalog, then select its
exact partition and Document identity. `prepareDocument` prepares a bounded change
offline using the matching shared codec. Its result owns the document ID,
lineage, operation count and payload. The application retains the original
mutation for recovery. Revision and collection pins bind historical reads to
the selected declaration, merge epoch and accepted state.

Include a Document partition in the actor binding to edit it in a callback.
`turn.changeDocument` accepts a typed change. Read the Document head before
deleting it. Changes and deletion participate in the decision that commits
the Table, KV, Queue acknowledgement and emitted records.

[Direct catalog operations](catalog.md)

## Query a retained revision

Use `prepareRevision` with the declared Queue, typed Document source, SQL,
parameters and distinct job, pin, release and append operation identities.
Save the returned publication before calling `publishRevision`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
