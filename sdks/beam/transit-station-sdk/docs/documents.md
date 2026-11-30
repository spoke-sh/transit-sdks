# Documents in a signed behavior

Restore the deployment's signed binding with `transit_behavior:restore/1`. Open
a Catalog client for its connection and principal, then bind it with
`transit_catalog:bind_behavior/2`. The client owns one joined native worker.
A callback passed to `transit_behavior:step/3` can read its declared Document
partition and change it in the same decision as its KV, Table, inbox and outputs.

```erlang
Id = binary:copy(<<13>>, 16),
Root = #{<<"replica">> => binary:copy(<<"00">>, 16), <<"sequence">> => <<"0">>, <<"ordinal">> => 0},
Edit = #{<<"object">> => Root, <<"field">> => <<"status">>, <<"observed">> => [],
         <<"value">> => #{<<"string">> => <<"handled">>}},
Change = #{<<"causal">> => #{<<"replica">> => binary:copy(<<"2a">>, 16),
                            <<"sequence">> => <<"1">>, <<"edits">> => [Edit]}},
{ok, Prepared} = transit_document:prepare(Id, 1, 0, Change, 65536),
{ok, ok} = transit_behavior:write_document(Turn, Prepared),
{ok, Head} = transit_behavior:document_head(Turn, Id),
1 = transit_document:revision(Head).
```

The shared codec checks the change's definition, identity, merge epoch, base
revision and byte budget. `change_document/6` compiles a proposal in the turn.
`delete_document/2` stages a deletion against a live head from the declared
partition. A tombstone carries the previous revision and the deletion revision.
The Catalog owns collection declaration and policy. A callback's process owns
the turn until it exits. A transport failure during settlement returns the
original binding and the claim turn when available.

## Publish a retained SELECT

Use `prepare_select` with the declared Queue, SQL, typed parameters and one source.
The source tag selects a Table (`table`), a binary KV prefix (`kv_prefix`) or a
Document revision (`document_revision`). Supply distinct original operation
identities for the job, pin and Queue append. A Document revision also requires
its own release operation.
Save the returned publication before calling `publish_select`. If a reply is
lost, publish the same saved bytes to recover its original Queue receipt. Read
the result with the saved query reference under the current source grant.
