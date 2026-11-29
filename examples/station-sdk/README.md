# Public Station SDK examples

The counter, requester and Table service use the application formats below.
The [neutral fixtures](../../tests/sdk/sdk-codecs-v1.json) give the exact bytes.

Executable installed examples are available in [Python](python/README.md),
[TypeScript](typescript/README.md), [Rust](rust/README.md), [Ruby](ruby/README.md),
[C](c/README.md), [C++](cpp/README.md), [Java](java/README.md) and
[.NET](dotnet/README.md), [Erlang](erlang/README.md) and [Elixir](elixir/README.md).
The [installed example schedule](../../tests/sdk/station_examples.py) checks a
counter call across process replacements and three queued mutations of a
declared Table. The schedule kills the service and authority after a signed
read, then again after settlement commits but before the service receives its
reply. A replacement process opens the original binding and verifies the
transaction identity and decision before consuming the next input. The earlier
[language-ring qualification](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/docs/history/qualification/verification.md#public-sdk-interoperability)
records results for the runtime revision identified there.

## Counter messages v1

Application type `transit.examples.counter`, version 1, uses four prefix bytes
`54 53 43 01` (ASCII `TSC` followed by version 1), then a one-byte tag. `Add` (1)
and `Total` (4) carry exactly eight following bytes, an unsigned little-endian
64-bit integer. `Read` (2) and `Start` (3) have no following bytes. Encoded size is
5 or 13 bytes. The service accepts `Add | Read`; the requester accepts
`Start | Total`. A role rejects other variants before invoking its handler.

This is an application payload inside the native Station envelope. A `Total`
variant is not an authenticated reply by itself. The requester verifies the
framework reply kind, recorded peer and saved correlation. `Start` records its
correlation in associated state with the call; receiving `Total` is a later turn.
Worker fields and host tasks do not preserve the request across a restart.

State keys `total`, `request` and `observed` use application type
`transit.examples.u64`, version 1: prefix `54 53 55 01` (ASCII `TSU`, version 1)
and exactly eight unsigned little-endian bytes. Full-width values stay integers;
JSON fixture values use decimal strings to avoid JavaScript rounding. Overflow,
negative values and booleans masquerading as integers reject before encoding.

## Query messages v1

A separate Table/query example uses type `transit.examples.query`, version 1,
with prefix `54 53 51 01` (ASCII `TSQ`, version 1). Initialize (1), Rows (3), Start
(4), Advance (5) and NotReady (6) have no following bytes. Insert (2) and Update
(7) carry an eight-byte signed little-endian key, a one-byte nullable marker
(0 = null, 1 = present) and, when present, an eight-byte signed little-endian
value. Delete (8) carries only the signed key. Encoded sizes are 5, 13, 14 or 22
bytes. The installed [Table service](TABLES.md) executes Insert, Update and Delete.
Readers consume verified relational results using a separate retained query.

All decoders require exact prefix/version, known tag, exact length and marker.
Reject truncated/trailing data and unsupported versions rather than guessing a
format. SDK failure policy determines whether malformed application input stays
pending or is explicitly blocked. The kernel treats application payloads as
opaque and does not validate these formats or the application's computation.
