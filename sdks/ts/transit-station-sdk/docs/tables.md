# Tables in a Station callback

Declare the Table through the [catalog](catalog.md) and include its exact
interpretation and name in the behavior binding. Use `turn.table(sql, parameters)`
for the declared Table and `turn.readTable(key)` for a typed point read. Staged
changes are visible to the same callback. Settlement records Table writes,
other participants, Queue input progress and outputs in the turn decision.

The [example](../../../../examples/station-sdk/typescript/README.md) applies
parameterized INSERT, UPDATE and DELETE commands and reads a retained Table
through an independent relational caller.
