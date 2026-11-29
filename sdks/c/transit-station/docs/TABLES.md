# Table changes inside a Station turn

The binding declares the Table name and exact catalog definition. Pass a
parameterized INSERT, UPDATE or DELETE to `transit_station_turn_table`.
Each parameter is a logical descriptor and atom, or a SQL NULL. The shared SQL
owner checks types, the Table grant, the binding and the transaction budget.

Pass key fields and cells to `transit_station_turn_read_table`. A missing row returns OK with a null owner. Read a present row with `transit_station_row_get`. Its fields and cells remain valid until `transit_station_row_destroy`.
A subsequent read in the same callback sees staged changes. The Table mutation
and consumed Queue input share their commit outcome. Standalone declarations,
catalog operations and saved snapshots use the [catalog client](CATALOG.md).
