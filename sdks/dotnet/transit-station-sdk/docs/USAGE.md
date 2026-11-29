# Declared Station behaviors

Restore the deployment's declaration and activation using
`Catalog.ActorBinding.Restore`. Open a catalog client with its signed
connection and credential. Call `BindBehaviorAsync` and `BootstrapAsync`
to open the original actor and initialize its durable head.

```csharp
var step = await session.StepAsync(turn => {
    turn.Put("last"u8.ToArray(), turn.Body.Copy());
    turn.Journal("handled"u8.ToArray());
});
```

A callback runs synchronously on the owned worker thread. The turn expires when
the callback returns. Reentrant and concurrent operations on the same client
are rejected. The step reports Idle, Recovering, Blocked or Committed.
`InspectAsync` reads the durable progress. A replacement restores the binding
and advances its recorded transaction. Use `ReleaseInputAsync(claimTurn)` for
the original settled input. Cancellation of an await can leave admitted work
running. Preserve the binding and claim ordinal to inspect its outcome.

[Counter and requester](../../../../examples/station-sdk/dotnet/README.md)
