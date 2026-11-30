# Declared Documents

Use the signed catalog client for Document declarations and their original
operation outcomes. In an actor callback, `ReadDocument` selects a 16-byte
identity in the declared Document partition. Construct a `DocumentProposal`
with its identity, merge epoch, expected base revision, proposed change and
byte budget. Call `ChangeDocument` or prepare it offline with `PrepareAsync`
and stage it with `WriteDocument`. A guarded deletion uses the previously
observed live head. Its tombstone identifies the deletion revision. Publication
follows the enclosing turn decision.
[Catalog lifecycle](CATALOG.md) · [Station behaviors](USAGE.md)

## Publish a retained SELECT

Use `PrepareSelectAsync` with the declared Queue, SQL, typed parameters and one source.
The source tag selects a Table (`table`), a binary KV prefix (`kv_prefix`) or a
Document revision (`document_revision`). Supply distinct original operation
identities for the job, pin and Queue append. A Document revision also requires
its own release operation.
Save the returned publication before calling `PublishSelectAsync`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
