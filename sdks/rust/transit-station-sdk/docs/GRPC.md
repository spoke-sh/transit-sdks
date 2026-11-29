# Finite RPC preparation and replay

`grpc_method` binds a local descriptor set and method path through Zig.
`prepare_grpc` encodes the finite request batch and ordered metadata. A
`GrpcMetadataValue::Secret` holds a deployment binding and version.

Restore the deployment's `capture::Declaration`. Call `client.create_capture`
and build a `capture::Request` with the saved route, the trust digest and the
prepared metadata and batch. Call `client.prepare_capture_member` for successive
ordinals starting at zero. Keep the original until the final member's receipt.
`CaptureError::Uncertain` retains the original action after a lost receipt.

The callback records `turn.freeze_request(&capture)` alongside application
state. A later notification calls `turn.complete_caller(&capture)`. An observed
result includes an effect, attempt, terminal and coverage. A closed-unknown
result preserves uncertainty about the remote operation.

Open replay under the reader's credential with
`client.open_replay(&capture.replay(&chain)?, replay::Policy::Captured)`.
Read ordered members until the reader yields verified completion. The reader
borrows its client exclusively. `completion()` retains the observed evidence.
Close the reader before using the client again. The installed Rust consumer
replays the complete authenticated unary response with its peer offline.
[HTTP and Exchange reads](HTTP.md)
