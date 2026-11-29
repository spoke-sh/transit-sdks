# transit-station-sdk for Rust

A signed catalog client binds a declared Station actor. A callback can read its
Queue input, propose KV, Table and Document changes, journal values and send
calls or replies. The transaction owner commits the input and its outputs.
[Behaviors and recovery](docs/USAGE.md) · [Counter and requester](../../../examples/station-sdk/rust/README.md)

Use the catalog client independently to manage Tables, Documents and other
declared resources. Unified queries support saved commands and owned Arrow
results. [Catalog](docs/CATALOG.md) · [Tables in callbacks](docs/TABLES.md) ·
[Documents](docs/DOCUMENTS.md) · [Unified query](docs/UNIFIED_QUERY.md)

The native codecs prepare bounded HTTP and gRPC request data. A replay reader
verifies retained Exchange members through its own current grant.
[HTTP](docs/HTTP.md) · [gRPC](docs/GRPC.md)

Build matching crate artifacts with `nix develop .#bindings --command just
bindings::rust-build`. The separate native package supplies the library and
requires its runtime closure. [Native package](../transit-native-station/README.md) ·
[Raw client](../transit-client/README.md)
