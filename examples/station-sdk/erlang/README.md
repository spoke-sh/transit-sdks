# Erlang signed application examples

The installed application accepts `service`, `requester` and `table` roles.
Supply a configuration with `url`, `seed_file`, the signed actor `binding`
and the destination's `peer_binding`. Both bindings come from the deployment.

```sh
erl -noshell -eval 'transit_erlang_counter:main(init:get_plain_arguments()), halt().' -extra config.json requester --commits 1
```

The counter stores the accepted total in KV. Its requester records the original
call correlation and checks the replying actor before writing the observed
value. The Table handler consumes a declared Queue input and applies its
parameterized Insert, Update or Delete in the same decision. Signed integers
and SQL NULL survive replacement by a host using the other BEAM language.

The [shared Table example](../TABLES.md) describes the application messages.
