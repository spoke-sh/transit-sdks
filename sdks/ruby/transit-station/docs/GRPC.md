# Finite gRPC capture and replay

`Transit::Station.prepare_grpc` takes the resource, namespace, bound method,
ordered metadata and finite outgoing messages. Prepare the canonical metadata
and batch before recording the request. Secret references identify the
deployment binding and version. [Actor usage](../README.md)

Restore the declaration with `Catalog::Capture::Declaration.restore`.
`Catalog::Capture::Request.new` accepts the declaration, saved route, trust
digest in hexadecimal, canonical metadata and batch data. Call
`client.create_capture`, then `client.prepare_capture_member(request, ordinal)`
starting at zero through the receipt whose `last` flag is true. A lost receipt
belongs to the same saved action, declaration and ordinal.

A callback records `turn.freeze_request(declaration)` together with its state.
A later notification calls `turn.complete_caller(declaration)` and checks the
disposition, effect, attempt and terminal evidence. For replay, use a catalog
client with the reader's own credential.

```ruby
client.open_replay(declaration.replay(chain)) do |reader|
  loop do
    item = reader.read
    break if item.is_a?(Transit::Station::Catalog::Replay::Completion)
    consume(item.ordinal, item.kind, item.data)
  end
end
```

The block closes the reader. Completion verifies the count, bytes and terminal
chain. A failed cursor or a cursor that already returned completion requires a
new open under current authorization. RPC replay reads the recorded messages
with the peer offline.
