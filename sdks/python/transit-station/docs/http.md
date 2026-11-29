# HTTP preparation and transcript replay

`prepare_http` prepares an owned HTTP request with the shared codec. Supply
secret references for connector interpolation. The worker records its intent
before contacting the peer. A missing response can leave an unknown outcome.

Restore the capture declaration and terminal chain with `ReplayReference.restore`.
Call `open_replay` on the signed catalog client using the reader's own credential.
Select `captured` or `require_unredacted`. Each read returns one owned member or
the verified protocol terminal. The reader checks ordinals, byte coverage and
the saved chain. A missing terminal leaves the read incomplete. Close the
reader to release its handle. Replaying never contacts the original peer.

[Catalog and authorization](catalog.md)
