# gRPC preparation and transcript replay

`prepare_grpc` prepares an owned gRPC request with the shared codec. Supply
secret references for connector interpolation. The worker records its intent
before contacting the peer. A missing response can leave an unknown outcome.

Restore the deployment's original with `capture.Declaration.restore`. Pass it to
`client.create_capture`. Construct a `capture.Request` with the declaration,
the serialized public route, its trust digest and the codec's `metadata` and
`batch` bytes. Call `client.prepare_capture_member(request, ordinal)` starting
at zero until the receipt's `last` flag is set. A repeated original ordinal
returns its existing receipt. Preserve the original declaration and request when
a response is lost. Trust files and resolved credential values belong to the worker.

The input callback stages `turn.freeze_request(declaration)` together with its
state changes. A later notification callback reads `turn.complete_caller(declaration)`
and commits the resulting state in its own decision. An observed terminal carries
the effect, attempt and transcript coverage. A closed-unknown outcome preserves
uncertainty about the peer.

Restore the capture declaration and terminal chain with `ReplayReference.restore`.
Call `open_replay` on the signed catalog client using the reader's own credential.
Select `captured` or `require_unredacted`. Each read returns one owned member or
the verified protocol terminal. The reader checks ordinals, byte coverage and
the saved chain. A missing terminal leaves the read incomplete. Close the
reader to release its handle. Replaying never contacts the original peer.

[Catalog and authorization](catalog.md)
