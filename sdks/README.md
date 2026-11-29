# Transit SDKs

Consumer applications start from the [handbook SDK section](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md).
Use the [data model](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/data-model.md) to choose data
representations, computation lifetimes and policies before selecting a language
API. SDK callers use the same data owners and accepted-operation semantics as
other supported interfaces; language coverage differs by operation. Custom
handlers add application behavior around those data operations.
Language directories own public APIs, native distribution packages and usage
guides. The [binding tooling](../bindings/README.md) owns generation, packaging
and installed-consumer checks.

| Source | Language |
| --- | --- |
| [zig](zig/README.md) | Zig |
| [python](python/README.md) | Python |
| [ts](ts/README.md) | TypeScript / Node.js |
| [rust](rust/README.md) | Rust |
| [go](go/README.md) | Go |
| [ruby](ruby/README.md) | Ruby |
| [c](c/README.md) | C |
| [cpp](cpp/README.md) | C++ |
| [java](java/README.md) | Java |
| [dotnet](dotnet/README.md) | .NET |
| [beam](beam/README.md) | Erlang and Elixir |

SDKs depend on shared implementation in `packages/`; runtime code in `apps/`
and `packages/` does not depend on SDKs. Board and its browser libraries remain
runtime components. Shared Zig client, Station and binding implementations stay
in `packages/zig/`. The Zig SDK re-exports their modules without copying source.

Station capture callers can recover the original preparation failure for an
accepted HTTP or finite gRPC input. The record identifies the input, proposed
request and diagnostic. Repeating preparation returns that same refusal.
A handler can settle it in a signed turn together with its application state
and input progress. No connector dispatch occurs for that input. Node callers
construct requests through the native codec and can also inspect and settle a
refusal recorded by another caller. A transport timeout requires inspection
of the original operation before reporting its outcome.

Logical descriptor APIs recognize `CAPABILITY` so callers can inspect application
Queue schemas. It has no public logical atom constructor. Ordinary logical value
codecs, casts, comparisons and JSON/Arrow export reject capability values,
including NULL containers whose declared type contains a capability. Request
handles require the native application's original ownership and current authority;
schema inspection grants neither. See the
[program contract](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/contracts/APPLICATION_PROGRAM_V1.md#protected-values).

Run `just prepare` from this repository before selecting a language build.
`just bindings::zig-test` checks shared module identity and builds the work-items
application outside both source checkouts.
