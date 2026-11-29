# Signed gRPC capture and replay

Use `transit_station_grpc_prepare` to prepare the public request. The method, RPC shape, descriptor digest, ordered metadata and length-framed messages define the request. Binary metadata preserves its original bytes. Credentials are versioned secret references.
The deployment supplies an immutable route and the digest of installed trust
material. Restore the original capture declaration and create it through the
signed catalog client.

Bind the prepared request with `transit_station_capture_grpc`. Save the request using `transit_station_capture_request_export` before calling `transit_station_capture_prepare_member`. Its receipt names the declaration, ordinal and whether this was the last member.
On an unknown outcome retry that member of the original request. The preparing
callback freezes the request together with its journal and input progress. The
connector owns dispatch under current authorization. The caller resolves the
original notification through `transit_station_turn_complete_caller`
and inspects disposition, effect, attempt, terminal status and retained coverage.

Open replay on a separately authorized catalog client with the original
declaration, terminal chain and redaction policy. Consume each ordered member
and the terminal result. The reader checks chain, member count, bytes and
gRPC status before establishing complete coverage. Replaying recorded bytes
works after a peer is taken offline and its credential is removed. Unknown
remote outcomes require the connector's reconciliation policy.
