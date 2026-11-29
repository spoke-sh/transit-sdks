# Transit Elixir Station SDK

This M11 public runner is qualified through the shared authority schedule.
`Transit.Station.Sdk` provides structs, behaviours and tagged results over the
shared [Erlang Station SDK](../transit-station-sdk/README.md). Applications supply
codecs, handlers and explicit recovery policy. The runner owns native preparation,
sequential dispatch and mutation gates. State fields and suspended tasks are local;
associated KV/Table state and recorded calls carry durable facts.

The SDK uses separate public-client, Station and native OTP artifacts on Linux
x86_64/OTP 28/Elixir 1.18. It preserves M9's `Transit.Station` low-level adapter.
No optional BEAM Arrow adapter is selected; original owned IPC is the result
interface. Registry publication and foreign Substrate workers remain outside scope.

See [installation, APIs, recovery and migration](docs/usage.md).
M15's [HTTP structs and replay API](docs/http.md) preserve current authorization,
owned binaries and joined disposal through the Erlang SDK.

M16 adds [finite RPC calls and captured replay](docs/grpc.md), including local
descriptor binding and explicit status-zero/unknown outcomes.

`Transit.Station.Sdk.Capture` prepares canonical HTTP and gRPC members and reads a sealed Exchange under the reader’s current grant. Save the original action on an uncertain write. A replay reader verifies the chain, member ordinals, byte count and terminal status.

Signed callbacks support [atomic Document changes and guarded deletes](docs/documents.md).

M18 adds [typed unified state queries](docs/unified-query.md), with owned nested
Arrow values, current source checks and explicit signed retry tokens.

[Direct Table callers](docs/catalog.md) provide typed declarations and mutations,
current inspection, explicit retained metadata and original-operation recovery.

[Logical values](docs/logical.md) provide owned recursive descriptors, exact wide
numbers, distinct cell states and bounded neutral codecs.

[Typed handler Tables](../transit-station-sdk/docs/tables.md) share general catalog schemas, stable row
identities, retained reads and explicit saved mutation steps across Erlang and Elixir.

Handler query failures use a typed callback with the authenticated origin,
correlation, result identity and reason. See
[negative query outcomes](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md#handler-query-failures)
for callback names, write budgets and recovery behavior.
