# Declared Documents

`Catalog::Client#prepare_document` prepares a declaration and
`document_operation` admits, inspects, executes or cancels the original
operation. A Station binding can include a Document partition in its turn.

Within a callback `turn.document_head(id)` selects a 16-byte identity and
returns its typed head or nil. Use `turn.change_document` with an ordered, merge
or causal change, the merge epoch and the expected base revision. Alternatively
prepare it before connecting with `Catalog::Documents.prepare_change` and pass
the resulting owned change to `turn.write_document`. A guarded deletion takes
the live head returned by the same declared partition. The resulting tombstone
records the deletion revision. Publication follows the enclosing turn decision.

[Catalog lifecycle](CATALOG.md) · [Station callbacks](USAGE.md)

## Query a retained revision

Use `prepare_revision` with the declared Queue, typed Document source, SQL,
parameters and distinct job, pin, release and append operation identities.
Save the returned publication before calling `publish_revision`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
