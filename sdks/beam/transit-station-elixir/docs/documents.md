# Documents in a signed behavior

`Transit.Station.Sdk.Behavior.restore/1` restores an installed actor binding.
Open the Catalog connection under that principal and call `Behavior.bind/2`.
Within a callback, Document, Table and KV changes share the input's decision.

```elixir
alias Transit.Station.Sdk.{Behavior, Document}

id = :binary.copy(<<13>>, 16)
root = %{"replica" => String.duplicate("00", 16), "sequence" => "0", "ordinal" => 0}
edit = %{"object" => root, "field" => "status", "observed" => [], "value" => %{"string" => "handled"}}
change = %{"causal" => %{"replica" => String.duplicate("2a", 16), "sequence" => "1", "edits" => [edit]}}

{:ok, prepared} = Document.prepare(id, 1, 0, change)
{:ok, :ok} = Behavior.write_document(turn, prepared)
{:ok, head} = Behavior.document_head(turn, id)
1 = Document.revision(head)
```

`Behavior.change_document/6` prepares a change within the turn.
`Behavior.delete_document/2` accepts a live head from the declared partition.
Read the tombstone's previous revision with `Document.revision/1` and its
deletion revision with `Document.deleted_revision/1`. The Catalog owns
collection declaration and policy. A callback's process owns the turn until it
exits. An uncertain settlement carries the original binding and the claim turn
when available.

## Publish a retained SELECT

Use `prepare_select` with the declared Queue, SQL, typed parameters and one source.
The source tag selects a Table (`table`), a binary KV prefix (`kv_prefix`) or a
Document revision (`document_revision`). Supply distinct original operation
identities for the job, pin and Queue append. A Document revision also requires
its own release operation.
Save the returned publication before calling `publish_select`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
