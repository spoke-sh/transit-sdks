# Ruby Station behaviors

Restore a deployment's saved declaration and activation with
`Transit::Station::Catalog::Behavior::Binding.restore(saved_json)`.
Open a signed catalog client with the binding's connection and principal.
`client.bind_behavior(binding)` opens that exact actor. `session.bootstrap`
initializes its durable head. A replacement can restore the same binding and
inspect its progress.

```ruby
session = client.bind_behavior(binding)
session.step do |turn|
  prior = turn.get('counter')
  n = prior ? prior.unpack1('Q<') : 0
  turn.put('counter', [n + 1].pack('Q<'))
  turn.journal('counted')
end
```

A successful step commits the claim, scoped mutations, journal and outputs
together. A step can return `:idle`, `:recovering`, `:blocked` or `:committed`.
`progress` reports the observed durable head. The callback's turn expires when
the block exits and belongs to its original thread and Fiber. Raising or leaving
the block early applies the selected failure policy. Application fields are
local to the host. `release_input(claim_turn)` closes the original settled
claim and returns its accepted position. An uncertain operation carries its
binding and the release ordinal, when applicable.

[Counter and requester](../../../../examples/station-sdk/ruby/README.md)
