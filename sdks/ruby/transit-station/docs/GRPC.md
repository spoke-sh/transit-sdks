# Finite RPC preparation and replay

Use `Transit::Station.grpc_method` with the exact descriptor and method.
`prepare_grpc` encodes request messages and metadata, including secret
references. For a retained finite Exchange, restore its declaration and chain
and open a replay reader on the signed catalog client. Completion includes the
original gRPC status. Read each member through the returned reader to establish
terminal coverage.

[Exchange reader](HTTP.md)
