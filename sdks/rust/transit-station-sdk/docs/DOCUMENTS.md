# Declared Documents

Prepare, admit, inspect and execute Document declarations with the signed
catalog client. A Station actor can bind a Document partition in its turn.
`turn.document_head(id)` returns its owned head for a 16-byte document identity.

Construct a `catalog::document::MutationProposal` with the expected merge
epoch, base revision, bounded change and byte limit. Call `turn.change_document`
or prepare it offline with `proposal.prepare(None)` and use
`turn.write_document`. Pass the observed head to `turn.delete_document` for
guarded deletion. The tombstone identifies the deletion revision. Changes and
deletions publish with the transaction decision.

[Catalog lifecycle](CATALOG.md) · [Station callbacks](USAGE.md)

## Query a retained revision

Use `prepare_revision` with the declared Queue, typed Document source, SQL,
parameters and distinct job, pin, release and append operation identities.
Save the returned publication before calling `publish_revision`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
