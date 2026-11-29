# Logical values

`transit/logical.hpp` exposes `transit::sdk::logical::Type`, `Atom` and `Cell` over
the [C logical API](../../../c/transit-station/docs/LOGICAL.md). Copies share
immutable owned trees. Constructors copy caller input, and child accessors return
independent owners. `native()` exposes a const C view borrowed from the C++ owner;
it does not borrow a native client.

```cpp
using namespace transit::sdk::logical;
auto type = Type::structure({
    {"amount", Type::decimal(38, 2), true, false},
    {"label", Type::scalar(TRANSIT_LOGICAL_UTF8), true, false}
});
auto cell = Cell::structure({
    Cell::atom(Atom::decimal(12500000)),
    Cell::atom(Atom::utf8("Ada"))
});
auto owned = Cell::decode(cell.encode());
```

`Type` factories cover the C model's admitted families: `scalar`, `decimal`, `timestamp`,
`structure`, `tagged_union`, `list`, `array` and `map`. Fields carry name, type,
nullable and optional flags. `Atom` factories cover exact signed/unsigned numbers,
decimal coefficients, finite floats, booleans, text, bytes, temporal carriers,
intervals and UUIDs. `Int128` and `Uint128` expose exact low/high limbs; ordinary
64-bit numbers have overloads. Decimal coefficients are interpreted using their
descriptor's scale.

`RANGE`, `MULTIRANGE` and `VECTOR` descriptors and present cells are unsupported
by this model, including nested occurrences. Decoding them throws
`transit::sdk::Error` with invalid-argument detail, matching the C owner.

`Cell` factories preserve `missing`, `null`, `type_error`, `atom`, `structure`,
`list`, `array`, `map`, `tagged_union`, `json` and `conflict`. An `Alternative`
contains a u64 counter, a 128-bit replica, a u16 operation ordinal and a NULL, type-error or present cell.
Alternatives are strictly ordered; a conflict contains two to eight of them.
`fields()`, `children()`, `entries()` and `alternatives()` return owned values.
Accessing the wrong kind throws `transit::sdk::Error` with invalid-argument detail.

`encode()` and `decode()` operate on owned neutral JSON bytes. They retain exact
128-bit values, float widths and signed zero. Invalid data or exceeded bounds
throws `transit::sdk::Error`; C++ allocation failure can also throw `std::bad_alloc`.
The C API's logical depth, node, name/data and JSON budgets apply unchanged.
Moved-from handles reject access; callers must still synchronize lifetime and
concurrent assignments to their own C++ wrapper objects.

These local models do not authorize I/O or expand Table/operator support.
Shared Zig owns type/domain validation and execution. See the
[logical contract](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/contracts/FUZE_TYPES_V1.md) and
[executed proofs](https://github.com/spoke-sh/transit/blob/f769f960618e53ce10ab3f1c016dc9f489b237e3/tests/README.md).

`Field.max_characters` is an `std::optional<uint32_t>`. A declared limit is a positive
32-bit integer and requires a UTF-8 field. It counts Unicode scalar values, not
bytes or UTF-16 code units. Nested fields, table-source row types and query
result columns preserve the constraint. Wire descriptors require
`max_characters`, using `null` for an unbounded field; missing or invalid
metadata is rejected. Local descriptor codecs validate this metadata; shared
Zig owns validation of values against the declared schema.

Conflict identities preserve a positive u64 counter, the full 128-bit replica ID
and a u16 operation ordinal. A zero checkpoint replica has ordinal zero. The
wire carries the counter and replica as decimal strings and the ordinal as a JSON number.
