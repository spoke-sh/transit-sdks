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

## Query a retained revision

Use `PrepareRevisionAsync` with the declared Queue, typed Document source, SQL,
parameters and distinct job, pin, release and append operation identities.
Save the returned publication before calling `PublishRevisionAsync`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
