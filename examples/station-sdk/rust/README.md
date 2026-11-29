# Rust Station examples

Run `transit-rust-counter CONFIG service --commits 1` or select `requester`.
The JSON configuration contains `url`, `seed_file`, `binding` and `peer_binding`.
Restore each actor’s saved declaration and activation. The requester writes its
correlation into the same transaction as the call. When it receives the reply it
checks both the recorded peer and correlation.

The `table_service` handler accepts Insert, Update and Delete casts against its
declared Table with BIGINT primary key `id` and nullable BIGINT `value`. The Queue
input and the parameterized Table mutation commit together.

[Shared application codecs](../README.md) · [Rust Station SDK](../../../sdks/rust/transit-station-sdk/README.md)

The `table` role applies an Insert, Update or Delete from its declared Queue to
its bound Table. The installed example proof replaces each process and checks
the accepted row and its nullable value after each decision.
