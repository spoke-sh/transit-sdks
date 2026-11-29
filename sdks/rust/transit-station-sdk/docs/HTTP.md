# HTTP preparation and replay

`prepare_http` uses the shared Zig codec to encode a bounded request. Its
owned metadata and body keep secret references separate from their bindings.

Restore the saved declaration and chain with `replay::Reference::restore`.
Open it with `client.open_replay(&reference, replay::Policy::Captured)` or
select `RequireUnredacted`. Each `reader.read()` returns an owned member or a
verified completion. A member carries its ordinal, protocol, kind and bytes.
Completion checks coverage, chain and status. Each read requires current
access. Call `reader.close()` to observe cleanup errors. Dropping the reader
also releases the local scope.

[Station behaviors](USAGE.md)
