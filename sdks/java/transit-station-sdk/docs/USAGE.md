# Java Station usage

Install the Station SDK, raw client, native client and native Station JARs at
the same release and contract revision, together with Gson. The Java 21 package
owns payload codecs and dispatches the application callback. The native host
verifies the declaration and signs operations for the supplied credential.

## Open an activation

Restore the binding provisioned for the Queue-backed actor. Keep the actor and
peer bindings across replacements. The realm and principal in the credential
must match the actor. The seed stays in the deployment.

```java
var actor = Behavior.Binding.restore(savedBinding);
var identity = new Credential(actor.connection().scope().resource().realm(),
                              actor.principal(), seedPath);
try (var client = Catalog.Client.open(config, identity, actor.connection())) {
    var session = client.bindBehavior(actor).join();
    session.bootstrap().join();
    var result = session.step(Behavior.Policy.STOP, turn -> {
        turn.journal(turn.input().body());
    }).join();
}
```

The callback may read or stage KV, declared Table and Document work, journal a
record, emit a message, or record a call and wait. These changes share the
decision that settles the input. A `Turn` can issue work only on its callback
thread during that invocation. Its input and returned values are owned.

## Progress and recovery

`step` returns `IDLE`, `RECOVERING`, `COMMITTED` or `BLOCKED`. A recovering
step continues previously accepted work. `inspect` reports the actor's durable
head and any pending transaction. `releaseInput` takes the original claim turn
and returns the accepted Queue position. Repeating the same release returns
that position. A future cancelled by its caller can still have a durable
outcome. Inspect with the original binding after losing a reply.

The [installed example](../../../../examples/station-sdk/java/README.md)
persists the call correlation together with its outgoing message. The reply
handler checks the saved correlation and authenticated peer. [Catalog reads
and mutations](CATALOG.md) use the same client and current authorization.
