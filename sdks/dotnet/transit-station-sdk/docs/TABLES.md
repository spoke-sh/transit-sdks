# Tables in Station callbacks

`BehaviorTurn.Table` accepts bounded SQL and typed descriptor/atom parameters.
A null parameter represents SQL NULL. `ReadTable` accepts field and cell pairs
for a primary key. It returns an owned row or null. Staged writes are visible
inside the callback. The Table change commits with the input and outputs.
Use the signed catalog client for Table declarations and independent reads.
[Catalog](CATALOG.md) · [Application example](../../../../examples/station-sdk/dotnet/README.md)
