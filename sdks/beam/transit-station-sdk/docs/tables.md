# Tables in a declared behavior

Declare the Table with the direct Catalog client, then bind its exact definition
and name in the actor declaration. The handler reads and stages changes with
its scoped behavior turn. In Erlang a read returns the typed fields and cells,
or `undefined` for an absent key.

```erlang
Field = #transit_logical_field{name = <<"id">>, type = int64},
Key = [{Field, {value, {atom, {signed, 42}}}}],
{ok, undefined} = transit_behavior:read_table(Turn, Key),
{ok, ok} = transit_behavior:table(Turn,
    <<"INSERT INTO items (id) VALUES ($1)">>, [{int64, {signed, 42}}]),
{ok, Key} = transit_behavior:read_table(Turn, Key).
```

The second read includes the turn's staged changes. The handler's return lets
Station decide the transaction with the inbox acknowledgment, application
changes and outputs. A stopped or blocked turn keeps its original identity.
Turn handles expire at the end of the callback and belong to its BEAM process.

Use `transit_catalog` or Elixir's `Transit.Station.Sdk.Catalog` for
standalone operations. Save the compiled intent with `save`. Restore it with
`restore(intent, Saved)` in Erlang or `restore(:intent, saved)` in Elixir, then
load the original bytes on the Catalog client. A reference returned by staging
can be saved and restored as `reference` for admission, inspection and execution.
The committed result carries the authoritative matched and affected counts.
