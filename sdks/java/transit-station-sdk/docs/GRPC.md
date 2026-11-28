# Finite RPC calls and captured replay

The public `Grpc` API shares request encoding, durable publication, call identity
and transcript verification with Zig. Bind a method using a local protoc
`FileDescriptorSet`; no remote reflection is used. The shared parser fixes the
exact path, streaming shape and complete descriptor digest. All four RPC shapes
use a finite outgoing batch committed before dispatch. Received messages cannot
produce additional sends on the same connection.

`Grpc.method(descriptorBytes, path)` returns `Grpc.Method`.
`Grpc.prepare(resource, namespace, request, messages, options)` returns an
immutable `Grpc.Prepared` with owned `Bytes`. Metadata is an ordered list of
`Grpc.Metadata` values containing either `Grpc.Literal(Bytes)` or
`Grpc.SecretRef(binding, BigInteger version)`. Duplicate and binary metadata are
preserved; message bytes are the original protobuf encoding. Full-width unsigned
identities use `BigInteger` and are validated before native access.

In a handler, `turn.stageGrpc(request)` advances one bounded upload step. Commit
false results and arrange another input. Once ready, call
`turn.callGrpc(connector, request)` and persist its returned correlation in the
same turn. Reconstruct the exact request after fresh ownership to resume staging.
`Grpc.ReplyCodec<T>` provides explicit `Application<T>` and `Received<T>` messages;
authenticate replies with `turn.requireReply` before using outcomes or control
acknowledgements. `Outcome.status()` is an `OptionalInt`: zero is observed `OK`,
while unknown outcomes have no status or complete replay reference.

`runner.openGrpc(outcome)` opens a runner-owned `Grpc.Reader`. `read()` returns a
`CompletableFuture<Optional<Grpc.Part>>`; each part owns at most 256 bytes. Read to
validated completion and close with `closeAsync()` or synchronous `close()`.
Cancellation invalidates the local reader and does not cancel remote execution.
Close joins outstanding native work. Already copied parts survive runner close.

`turn.retryGrpc(connector, parent, request)` requests an explicit linked attempt;
`turn.releaseGrpc(connector, resource, exchange)` releases the caller hold.
Both return correlations to persist and authenticate on reply. Duplicate release
remains safe after cleanup without a transcript read grant.

Limits are 64 messages, 16 KiB per message, 64 KiB total framed outgoing data,
8 KiB canonical metadata and 64 KiB for the local descriptor. Empty messages and
an empty batch differ. Secret metadata contains a reference, never a secret
value. Deployment fixes endpoint, TLS, method/shape/schema and credential scope;
see the [worker guide](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/apps/transit-station-grpc-worker/README.md).

Replay checks current resource policy for every part, including after returning
a prefix. Prefixes remain provisional until completion. Read failure is sticky;
close and reopen after policy restoration. Replay needs no dialing or secret
resolution. Pending uncertain mutations and overlapping operations reject.
Local reader disposal does not release durable history. Retry requires the exact
request, original deadline/attempt budget and explicit worker policy; it creates
a new effect and does not change the parent's outcome. Release does not retire
or erase capture. Control calls require a fresh worker `poll` activation.

`just bindings::java-sdk-test` exercises clean installed packages against the
actual worker and independent TLS peer. It covers staged host replacement,
full-width identities, original binary/Unicode protobuf, status zero, authenticated
outcome/control replies, prefix revocation, sticky replay, joined cancellation,
retry refusal without a child/send and disposal before/after cleanup. Shared
fixtures also distinguish unknown from zero and reject truncated outcomes. See
[executed proof details](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/README.md).

Outcome and rejection values own `diagnostic()` after the codec/native buffer is
released. It retains the exact protocol status, exchange identity and inspection
guidance. A completed response does not establish business success or permit a
retry; rejected input does not settle earlier work. Original details absent from
the reply are explicitly unrecorded. See the
[shared SDK diagnostic contract](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md#structured-failure-details).

## Original diagnostic evidence

Use `runner.grpcDiagnostic(outcome, kind)` after the runner has no pending
mutation. Select `ExchangeDiagnosticKind.CAPTURE_FAILURE` or `ExchangeDiagnosticKind.NATIVE_EFFECT`; the result is `CompletableFuture<Optional<JsonObject>>`.
Capture evidence is the original retained local failure; native effect evidence
reports the independently recorded effect outcome. Absence does not establish
success. Reads work after exchange retirement while the evidence remains readable.
They require current capture-resource access; native effect reads additionally
require inspection of the connector PID. Permission, stale-cut and integrity
failures remain read errors. These operations do not open a replay cursor,
resolve credentials, dispatch, resume or retry an effect. See the
[shared diagnostic semantics](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/handbook/reference/sdks.md#structured-failure-details).
