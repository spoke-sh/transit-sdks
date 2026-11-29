# HTTP preparation and transcript replay

`prepareHttp` prepares an owned HTTP request with the shared codec. Supply
secret references for connector interpolation. The worker records its intent
before contacting the peer. A missing response can leave an unknown outcome.

Restore the saved deployment declaration with `capture.Declaration.restore` and
pass it to `client.createCapture`. Construct a `capture.Request` with that
declaration, the public route JSON, the trust digest and the prepared request.
Call `client.prepareCaptureMember(request, ordinal)` in ascending order until
the receipt has `last` set. Repeating the same ordinal can recover a lost
receipt. The worker resolves certificate files and credential references.

Use `turn.freezeRequest(declaration)` in the original input callback. In the
notification callback, `turn.completeCaller(declaration)` returns the observed
effect and attempt, coverage, terminal and any recorded failure. State and
the notification acknowledgement commit in the same turn.

Restore the capture declaration and terminal chain with `replay.Reference.restore`.
Call `openReplay` on the signed catalog client using the reader's own credential.
Select `captured` or `require_unredacted`. Each read returns one owned member or
the verified protocol terminal. The reader checks ordinals, byte coverage and
the saved chain. A missing terminal leaves the read incomplete. Close the
reader to release its handle. Replaying never contacts the original peer.

[Catalog and authorization](catalog.md)
