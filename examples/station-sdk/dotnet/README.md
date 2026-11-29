# .NET Station examples

The counter and requester use saved actor declarations. Set `url`, `seed_file`,
`binding` and `peer_binding` in the JSON configuration. Run the counter binary with
`CONFIG service --commits 1` or select `requester`. The requester saves its call
correlation and checks the original peer when it commits the reply.

`Handlers.TableService` applies a typed Insert, Update or Delete cast to its
declared Table. Its BIGINT primary key is `id` and its nullable BIGINT column
is `value`. The input and mutation commit in one actor transaction.

[Application codecs](../README.md) · [.NET Station SDK](../../../sdks/dotnet/transit-station-sdk/README.md)

The `table` role applies an Insert, Update or Delete from its declared Queue to
its bound Table. The installed example proof replaces each process and checks
the accepted row and its nullable value after each decision.
