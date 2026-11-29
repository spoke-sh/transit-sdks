# Tables in Station behaviors

Use `turn.table(sql, parameters)` for bounded DML against the actor’s declared
Table. Supply each parameter as `Some((Descriptor, Atom))` or `None` for SQL
NULL. `turn.read_table(key)` accepts typed field and cell pairs and returns an
optional owned row. The callback can read its staged changes. The enclosing
transaction commits the mutation with the input and outputs.

Use a separate signed catalog client for Table declarations, independently
retained cuts, and original-operation inspection.
[Catalog reference](CATALOG.md) · [Application example](../../../../examples/station-sdk/rust/README.md)
