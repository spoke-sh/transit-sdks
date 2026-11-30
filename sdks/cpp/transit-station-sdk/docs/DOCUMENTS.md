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

## Publish a retained SELECT

Use `prepare_select` with the declared Queue, SQL, typed parameters and one source.
The source tag selects a Table (`table`), a binary KV prefix (`kv_prefix`) or a
Document revision (`document_revision`). Supply distinct original operation
identities for the job, pin and Queue append. A Document revision also requires
its own release operation.
Save the returned publication before calling `publish_select`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
