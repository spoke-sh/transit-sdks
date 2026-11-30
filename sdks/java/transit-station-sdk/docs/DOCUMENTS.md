# Java Document changes

Read an actor's declared Document partition with `Behavior.Turn.documentHead`.
A live head identifies its accepted revision. A deleted head retains that prior
revision and the deletion revision. Use the observed live head for a guarded
deletion. A stale cut cannot delete a later state.

A `DocumentChanges.Proposal` binds the document ID, merge epoch, base revision
and byte budget to either causal edits or an ordered replacement. Causal edits
identify their replica, sequence, target and observed dots. An ordered change
carries a path, immutable parts and typed nodes.

```java
var edit = new DocumentChanges.FieldEdit(DocumentChanges.Dot.ROOT, "status",
    List.of(), Optional.of(new DocumentChanges.StringValue("handled")));
var change = new DocumentChanges.Causal(replicaId, BigInteger.ONE, List.of(edit));
turn.changeDocument(new DocumentChanges.Proposal(documentId, BigInteger.ONE,
    BigInteger.ZERO, 65536, change));
var head = turn.documentHead(documentId).orElseThrow();
```

Within a callback, a subsequent read observes the staged change. The actor's
decision commits the input and Document together. For independent declaration,
mutation and retention, use the [catalog API](CATALOG.md).

## Publish a retained SELECT

Use `prepareSelect` with the declared Queue, SQL, typed parameters and one source.
The source tag selects a Table (`table`), a binary KV prefix (`kv_prefix`) or a
Document revision (`document_revision`). Supply distinct original operation
identities for the job, pin and Queue append. A Document revision also requires
its own release operation.
Save the returned publication before calling `publishSelect`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
