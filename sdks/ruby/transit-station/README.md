# Ruby Station SDK

`require 'transit/station'` loads the declared behavior, catalog and read APIs.
Install the matching `transit-client`, `transit-station` and native gems.
The signed catalog client owns its native worker and releases it at block exit.

- [Declared behaviors and callback lifetime](docs/USAGE.md)
- [Catalog operations](docs/CATALOG.md) and [logical values](docs/LOGICAL.md)
- [Tables](docs/TABLES.md) and [Documents](docs/DOCUMENTS.md)
- [HTTP](docs/HTTP.md) and [finite gRPC](docs/GRPC.md) preparation and replay
- [Unified query](docs/UNIFIED_QUERY.md)
- [Installed counter and requester](../../../examples/station-sdk/ruby/README.md)
