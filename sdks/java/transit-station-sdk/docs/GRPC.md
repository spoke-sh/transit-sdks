# Finite RPC calls and captured replay

Use `Grpc.method` with descriptor bytes and the method path to bind the exact
descriptor digest and streaming shape. `Grpc.prepare` accepts ordered metadata
and a finite list of protobuf messages. Binary metadata uses `Grpc.Literal`
with owned bytes. A `Grpc.SecretRef` carries a binding and version. The worker
resolves the secret under its deployment policy.

Restore the declaration from its saved binding. Construct a `Capture.Request`
with the original route, its installed trust digest, and the prepared metadata
and batch. Persist the declaration and original request before preparation.

```java
client.createCapture(capture).join();
var request = new Capture.Request(capture, route, Optional.of(trustDigest),
                                  prepared.metadata(), prepared.batch());
for (long ordinal = 0; ordinal < capture.maxMembers(); ordinal++) {
    var receipt = client.prepareCaptureMember(request, ordinal).join();
    if (receipt.last()) break;
    if (ordinal + 1 == capture.maxMembers()) throw new IllegalStateException("Incomplete request");
}
```

A callback freezes the request with `turn.freezeRequest(capture)` and commits
it together with the actor's state. A later callback calls
`turn.completeCaller(capture)` to obtain the disposition, effect, attempt,
terminal and coverage. A closed-unknown outcome retains uncertainty about
remote execution. `Capture.Uncertain.savedAction()` preserves the exact
original action when the client cannot establish its receipt.

A reader opens the capture and terminal chain through its own authorized
catalog client. Read each `Replay.Member` in ordinal order until
`Replay.Completion` verifies the counts, bytes, chain and status. An observed
gRPC status of zero means OK. Each read checks the current grant. Close the
reader to release its local cursor. Replay uses the retained transcript with
the RPC peer offline. [Activation and recovery](USAGE.md)
