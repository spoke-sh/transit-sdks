# C++17 Station counter and Table service

The installed `transit-cpp-counter` runs an application callback on a signed
Station activation. Pass the authority URL, role, seed file, original actor
binding, peer binding and number of committed inputs.

```sh
transit-cpp-counter "$url" service "$seed" "$actor_binding" "$requester_binding" 1
```

The `service` role handles Add casts and authenticated Read calls. The
`requester` role records a correlation, verifies the reply's origin and saves
the total. Each role uses its declared Queue and state KV. The `table` role
accepts Insert, Update and Delete casts over a Table with a BIGINT primary
key `id` and nullable BIGINT `value`. Parameters, input progress and outputs
share the actor's database transaction. Reopen the saved binding after a host
replacement. A failure to observe completion can leave accepted work unresolved.

[Application message codecs](../README.md) · [Public C++ SDK](../../../sdks/cpp/transit-station-sdk/README.md)
