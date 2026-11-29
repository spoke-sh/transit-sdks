# Tables in Station behaviors

The binding names the declared Table. Call `turn.table(sql, parameters:)` for a
bounded mutation or `turn.read_table(key)` to read a typed key inside the same
callback. A parameter is nil or a pair of `:type` and `:atom`. A key column has
a `:field` and `:cell` from `Transit::Station::Logical`. The enclosing decision
publishes the Table change with the input acknowledgement.

For independent Table declarations and reads use the signed catalog client.
[Catalog operations](CATALOG.md) · [Application example](../../../../examples/station-sdk/ruby/README.md)
