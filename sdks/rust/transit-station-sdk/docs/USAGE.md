# Declared Station behaviors

Restore a saved declaration and activation with `behavior::Binding::restore`.
Open a signed `catalog::Client` using the binding’s connection, its principal
and the deployment’s credential. Call `client.bind_behavior(binding)` and
`session.bootstrap()` to initialize its durable head.

```rust
use transit_station_sdk::behavior::FailurePolicy;

let step = session.step(FailurePolicy::BlockInput, |turn| {
    turn.put(b"last", &turn.body().to_vec())?;
    turn.journal(b"handled")
})?;
```

A step returns `Idle`, `Recovering`, `Blocked` or `Committed`. Inspect
`session.progress()` for the durable turn and pending work. A callback borrows
the client exclusively and stays on its thread. Returning an error or unwinding
submits the failure for the original scope. Host termination leaves recorded
progress available to the replacement. An uncertain mutation carries its saved
binding and, when known, the claim ordinal. Recover the original identity.

A call returns a correlation. Save it in the same turn and compare it and the
peer on receipt of a reply. An input hold can be released with
`session.release_input(claim_turn)`. Repeating the release returns its original
accepted position. [Counter and requester](../../../../examples/station-sdk/rust/README.md)
