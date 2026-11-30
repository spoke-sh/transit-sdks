# Running a transactional Station behavior

Restore the saved binding with `transit_behavior:restore/1` and open the catalog client using its connection and the actor’s credential. Bind the client to the actor and call `transit_behavior:bootstrap/1`. The declaration identifies the inbox Queue, state and control KV, Table, journal Stream and outbox Queue.

`transit_behavior:step/3` invokes the handler within one activation. Read the input, stage KV or Table changes, and record any replies or outgoing work before returning. The database settles these writes and the exact leased input together. `transit_behavior:progress/1` reports the retained pending original after interrupted settlement. A replacement binds the same actor and resumes from that decision.

Use `transit_retained` to read a finite query. Save its signed request before dispatch. The result cursor carries the original basis, schema and cumulative row count. Terminal coverage certifies the final count. Current grants apply to repeated reads as well as new pages. [Runnable counter and Table service](../../../../examples/station-sdk/erlang/README.md) · [Catalog operations](catalog.md)
