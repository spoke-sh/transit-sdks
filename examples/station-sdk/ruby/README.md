# Ruby Station examples

The counter and requester each use a saved declaration, a Queue inbox and the
deployment's grants. Run `transit-ruby-counter CONFIG service --commits 1`
or select `requester` to run its peer. Supply `url`, `seed_file`, `binding`
and `peer_binding` in the JSON configuration. Each binding contains its actor
declaration and activation. The requester verifies the peer identity and its
saved correlation before committing the reply.

`Transit::Examples::TableService` handles Insert, Update and Delete messages
against the declared Table with BIGINT primary key `id` and nullable BIGINT
`value`. The shared transaction commits the Queue input with the mutation.

[Shared application codecs](../README.md) · [Ruby Station SDK](../../../sdks/ruby/transit-station/README.md)

The `table` role applies an Insert, Update or Delete from its declared Queue to
its bound Table. The installed example proof replaces each process and checks
the accepted row and its nullable value after each decision.
