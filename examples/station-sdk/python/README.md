# Python public SDK examples

The counter and requester share versioned application codecs. Each role has a
saved Station binding and an independently declared inbox. The counter reads or
updates its bound state KV. The requester records its correlation, checks the
reply origin and stores the total in the same transaction that acknowledges its
Queue input.

Run `transit-python-counter service CONFIG --commits 1` for the counter. Use
`requester` for its peer. CONFIG contains the authority `url`, `seed_file`,
`binding` and `peer_binding`. Each binding is a saved declaration and activation.
The deployment provisions the named KV, Table, Streams and Queues, the peer
mailbox routes, and the corresponding grants before starting the roles.

`TableService` executes Insert, Update and Delete casts against the Table named
by the binding. Supply the declared BIGINT primary key `id` and nullable BIGINT
`value` columns. The shared SQL owner binds parameters and commits the Table change
with the input. For a read, open the relational query using the caller's original
Table binding and retained snapshot. `read_rows` takes the resulting reference,
a starting ordinal and a row callback. It returns the terminal row count when the
shared reader verifies completion. The caller closes the original query.

[Application codecs and cross-language examples](../README.md)

The `table` role applies an Insert, Update or Delete from its declared Queue to
its bound Table. The installed example proof replaces each process and checks
the accepted row and its nullable value after each decision.

An optional `timeout_ms` in the configuration sets the transport deadline for each SDK request.
