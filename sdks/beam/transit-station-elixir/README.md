# Transit Elixir Station SDK

`Transit.Station.Sdk.Behavior` runs application callbacks over a signed actor binding. The transaction commits the input Queue acknowledgement together with state changes, journal records and outbox intents. After replacement, restore the saved binding and inspect the original transaction before dispatching another input. [Behaviors and recovery](docs/usage.md)

The SDK opens catalog and retained-result clients under the caller’s current grants. Each signed read binds the result reference and cursor. [Catalog](docs/catalog.md) · [Tables](docs/tables.md) · [Documents](docs/documents.md) · [Query operations](docs/unified-query.md) · [Logical values](docs/logical.md)

The HTTP and gRPC codecs prepare bounded requests. `Transit.Station.Sdk.Capture` reads recorded outcomes and transcript members. [HTTP](docs/http.md) · [gRPC](docs/grpc.md)

Packages require the matching native Station closure. The public examples include a counter, a requester and a Table service. [Installed Elixir examples](../../../examples/station-sdk/elixir/README.md)
