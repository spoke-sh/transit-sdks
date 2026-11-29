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
