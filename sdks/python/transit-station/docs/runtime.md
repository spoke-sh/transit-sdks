# Station behavior sessions

An actor binds its activation, behavior definition, control KV, state KV, Table,
optional Document, inbox Queue, journal Stream and outbox Queue. Restore the
binding before calling `bind_behavior` on a signed catalog client. The authority checks
the current activation and grants on each operation.

Use `session.step(handler)` to dispatch one input. The handler reads the
input body, origin, correlation and claim turn. It stages reads and writes
through the supplied turn. A successful callback submits one decision for
the Queue acknowledgement, state mutations and outputs. An exception submits
the chosen failure policy. The returned outcome distinguishes committed,
recovering, blocked and idle. Inspect the original binding after uncertainty.

`session.open()` gives explicit control of `finish()` and `fail()`. Either
ends the local scope. A turn belongs to the thread that opened it. Work and
settlement from another thread fail with `Busy`. Recover a lost reply through the original binding and
recorded turn. Use `release_input` with the original claim turn for explicit input
release. Closing the catalog client releases its local native handle.

Calls record the destination inbox and return a durable correlation. Save it
in the behavior state. Authenticate the origin and check that correlation when
consuming the later reply. Advisory cancellation and timeout are independent
of the remote application's outcome.

With `catalog.AsyncClient`, await `bind_behavior(binding)` and
`session.step(handler)`. The synchronous handler and its decision run on the
client's owned worker. Other client operations report `Busy` while the worker
is occupied. Cancelling the await leaves the admitted step running. Await
`session.last_step()` to observe its result or exception again, including after
`await client.close()` joins the worker. This observation lives in the current
process. After replacement, inspect the saved binding at the authority.
