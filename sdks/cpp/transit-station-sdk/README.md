# Transit public Station C++ SDK

Use the signed catalog client to open a Station activation. Its saved binding
identifies the actor, Queue, state KV, Table and output Streams. The handler
reads one input and records its changes, progress and outputs in one database
transaction. After host replacement, open the original binding and inspect
the durable head.

- [Installation and callback lifetime](docs/USAGE.md)
- [Catalog and original operations](docs/CATALOG.md)
- [Logical types and cells](docs/LOGICAL.md)
- [Table changes and reads](docs/TABLES.md)
- [Document changes and guarded removal](docs/DOCUMENTS.md)
- [HTTP capture](docs/HTTP.md) and [gRPC capture](docs/GRPC.md)
- [Unified queries](docs/UNIFIED_QUERY.md)

The public declarations live in [transit/station.hpp](include/transit/station.hpp).
The [installed C++ example](../../../examples/station-sdk/cpp/README.md) runs the counter,
requester and Table handlers against saved declarations.
