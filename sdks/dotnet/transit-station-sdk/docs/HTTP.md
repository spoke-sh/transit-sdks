# HTTP preparation and retained replay

The HTTP codec encodes bounded application requests with explicit credential
references. Restore a retained Exchange declaration and chain with
`Catalog.ReplayReference.Restore`. Open a reader with the signed client's
`OpenReplayAsync`. Each `ReadAsync` returns an owned member or verified
completion. Completion checks the status, ordered member count, bytes and
chain. Use `await using` to release the reader and its scope.
[Station behaviors](USAGE.md)
