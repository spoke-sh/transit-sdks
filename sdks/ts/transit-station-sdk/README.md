# TypeScript Station SDK

`@transit/station` exposes database-backed behavior sessions, signed catalog and query
clients, and local native codecs. Install it with the matching client and native
Station packages. The shared implementation checks the exact contract definition
when opening a session.

Open a signed `catalog.Client` with a credential and catalog connection. Restore the
actor's saved binding and call `bindBehavior` on the client. The binding identifies
the behavior, activation, control and state resources and declared mailboxes.
`session.bootstrap()` initializes the declaration under the provisioning grant.
Inspect progress and open a callback through the same bound session.

- [Queue inputs, callback scope and recovery](docs/runtime.md)
- [Table access within a callback](docs/tables.md)
- [Direct Document changes and retained reads](docs/documents.md)
- [HTTP request preparation and replay](docs/http.md)
- [Finite RPC preparation and replay](docs/grpc.md)
- [Catalog, metadata and original operation recovery](docs/catalog.md)
- [Logical value codecs](docs/logical.md), [relational queries](docs/relational.md) and [unified queries](docs/unified-query.md)
- [Executable examples](../../../examples/station-sdk/typescript/README.md)
