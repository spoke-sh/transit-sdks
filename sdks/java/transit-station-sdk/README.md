# Transit Java Station SDK

The Java 21 SDK binds a signed Queue-backed actor and executes application
callbacks over the shared native Station implementation. A single transaction
can settle the input and commit KV, Table, Document, journal and outbox changes.
The deployment supplies the actor declaration, activation and signing credential.
[Actor activation and recovery](docs/USAGE.md) · [Table mutations](docs/TABLES.md)
· [Document changes](docs/DOCUMENTS.md)

The [catalog client](docs/CATALOG.md) supports declarations, typed DML, current
inspection, explicit retention and saved-intent recovery. [Unified queries](docs/UNIFIED_QUERY.md)
expose owned Arrow values through bounded futures. The [logical value guide](docs/LOGICAL.md)
describes the supported descriptors and exact scalar and nested values.

Build the client, Station and native host JARs together in the bindings shell.
The [installed examples](../../../examples/station-sdk/java/README.md) run
separate service, requester and Table actors. Applications use the raw
[client package](../transit-client/README.md) independently when they only need
its operations.
