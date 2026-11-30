# HTTP requests and captured replay

Use `transit_http:prepare/5` to encode the declared request and its finite payload. Keep references to credentials in the declaration. Restore the exchange declaration with `transit_capture:restore/1`. The actor records the request in its outbox transaction and the registered connector reconciles the original effect after replacement. [Behavior lifetime](usage.md)

Open the saved capture reference with `transit_capture:open/3`. Read members with `transit_capture:read/1` and inspect the reader’s coverage before treating the transcript as complete. Close the reader after use. A recorded outcome can remain unresolved after the remote peer has received the request. An explicit follow-up preserves the relationship to that original exchange.
