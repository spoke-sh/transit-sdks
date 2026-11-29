# Finite RPC capture and replay

`Grpc.PrepareAsync` converts a bound method, ordered metadata and a finite
outgoing message batch to canonical bytes using the shared native codec. A
`Grpc.SecretRef` holds the binding and secret version.

Restore the original `Catalog.CaptureDeclaration`, call
`client.CreateCaptureAsync`, and construct a `Catalog.CaptureRequest` from
the declaration, saved route, installed trust digest, metadata and batch. Call
`PrepareCaptureMemberAsync` for successive ordinals starting at zero until
the receipt's `Last` property is true. A lost receipt carries the original
saved action in `Catalog.Uncertain`.

The input handler records `turn.FreezeRequest(declaration)` in the same
transaction as its state. A later notification calls
`turn.CompleteCaller(declaration)`. The disposition and coverage describe the
observed or unresolved remote operation.

Open the transcript using a catalog client with the reader's credential.

```csharp
await using var reader = await client.OpenReplayAsync(declaration.Replay(chain));
while (await reader.ReadAsync() is Catalog.ExchangeMember member)
    Consume(member.Ordinal, member.Kind, member.Data);
var terminal = reader.Completion;
```

The terminal verifies ordinal, byte and chain coverage and the original RPC
status. A fresh reader rechecks current authorization. The installed .NET
consumer verifies one authenticated call followed by replay with the peer
offline. [HTTP and Exchange reads](HTTP.md)
