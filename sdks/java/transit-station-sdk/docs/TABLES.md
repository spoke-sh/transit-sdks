# Tables in Java actor transactions

A binding records the declared Table. Use `Behavior.Turn.table` with prepared
SQL and typed parameters. An empty `Optional<Behavior.Parameter>` represents
SQL NULL. Use `readTable` with the full primary key. It returns owned typed
cells and sees writes staged by that callback.

```java
var type = Logical.Scalar.INT64;
var id = new Logical.Signed(BigInteger.valueOf(42));
turn.table("INSERT INTO readings (id,value) VALUES ($1,$2)",
           List.of(Optional.of(new Behavior.Parameter(type, id)), Optional.empty()));
var key = List.of(new Behavior.RowCell(new Logical.Field("id", type), new Logical.Present(id)));
var row = turn.readTable(key);
```

The actor commits the Table mutation with its input settlement and other
declared changes. Use the [catalog client](CATALOG.md) for independent Table
operations and retained reads. The [installed Table actor](../../../../examples/station-sdk/java/README.md)
processes insert, nullable update and delete casts across process replacements.
