# Document changes inside a Station turn

Provision a Document partition in the actor declaration. Each change names the
16-byte document identity, merge epoch, original base revision and encoded byte
budget. A causal change includes its replica, sequence and ordered edits.
Field assignment, observed removal, sequence insertion, element replacement
and span erasure preserve dots and observed alternatives. An ordered change
supplies nodes, a selected path and optional source parts.

Use `Turn::change_document` for either change kind and `Turn::document_head` to inspect the result. Pass the observed `DocumentHead` to `delete_document`.
A missing head, a live revision and a tombstone are distinct. The head retains
the accepted partition and content cut that guards deletion. The callback
can inspect a staged successor before settlement. The shared transaction
commits the Document, other participants and input progress together.

[Creating and inspecting Document declarations](CATALOG.md)
