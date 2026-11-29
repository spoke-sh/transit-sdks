# HTTP requests and retained responses

`Http.prepare` encodes the request's method, target, header templates and body
through the shared native HTTP codec. Use `Http.SecretRef` for deployment
credentials. The caller keeps the exact prepared metadata, body, original route
and installed trust digest.

```java
var prepared = Http.prepare(resource, namespace,
    new Http.Request(Http.Method.POST,
        List.of(new Http.Literal("/items/"), new Http.Variable("id", "λ /")),
        List.of(new Http.Header("Authorization", List.of(
            new Http.Literal("Bearer "), new Http.SecretRef("api", BigInteger.valueOf(7)))))),
    body, new Http.Options(endpointRevision, reconcileBeforeMillis, 1));
var request = new Capture.Request(capture, route, Optional.of(trustDigest),
                                  prepared.metadata(), prepared.body());
```

Use the [Exchange preparation and callback sequence](GRPC.md) to prepare each
request member, freeze the original in the actor decision and inspect the
notification. HTTP completion carries the observed status and terminal coverage.
An uncertain remote outcome requires its recorded connector policy.

Open replay under a separately authorized client with
`client.openReplay(capture.replay(chain), Replay.Policy.CAPTURED)`. The
`REQUIRE_UNREDACTED` policy requires the corresponding disclosure grant.
Completion verifies byte coverage after the final response member. Closing the
reader releases its cursor. Durable capture abandonment and retirement are
explicit operations on the catalog client.
