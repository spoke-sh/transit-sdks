# Table changes inside a Station turn

The binding declares the Table name and exact catalog definition. Pass a
parameterized INSERT, UPDATE or DELETE to `Turn::table`.
Each parameter is a logical descriptor and atom, or a SQL NULL. The shared SQL
owner checks types, the Table grant, the binding and the transaction budget.

Use `Turn::read_table` with a `TableRow` of key fields and cells. An optional owned row preserves all field types and cell states.
A subsequent read in the same callback sees staged changes. The Table mutation
and consumed Queue input share their commit outcome. Standalone declarations,
catalog operations and saved snapshots use the [catalog client](CATALOG.md).
