# HTTP preparation and replay

`Transit::Station.prepare_http` encodes bounded application request data using
the shared HTTP codec. Secret values use deployment references. Restore a saved
Exchange declaration and chain using `Catalog::Replay::Reference.restore`.

```ruby
client.open_replay(reference, policy: :captured) do |reader|
  loop do
    part = reader.read
    break if part.is_a?(Transit::Station::Catalog::Replay::Completion)
    consume.call(part.ordinal, part.kind, part.data)
  end
end
```

The signed client uses its own current grants. Each member owns its decoded
bytes. Completion verifies the member count, byte count, chain and terminal
status. Select `:require_unredacted` when a redacted member is unacceptable.
Closing the block releases the local replay scope.

[Station callbacks](USAGE.md)
