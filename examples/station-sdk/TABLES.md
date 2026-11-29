# Queued Table example

The Table service processes one Insert, Update or Delete cast from its declared
Queue. Before starting the service, the deployment creates the Table through
the Catalog, grants the service access, and supplies the Table and Queue bindings
in the saved activation. The Table has a signed 64-bit primary key `id` and a
nullable signed 64-bit column `value`.

## Commands and progress

Each command carries the key and, for Insert and Update, the value in the
[application message format](README.md#query-messages-v1). The service builds a
parameterized SQL statement against the bound Table. The shared SQL owner
validates it. The turn commits the Table change together with acknowledgment of
the original Queue input. A caller recovering an uncertain commit uses its saved
signed request. A newly sent cast has its own input identity.

The [installed example schedule](../../tests/sdk/station_examples.py) checks the
durable row after each process replacement. It inserts the largest signed 64-bit
key with the smallest signed value, sets the value to SQL NULL, then deletes
the key. It also checks the two counter actors' completed inputs and original
call correlation after the authority restarts.

## Reading rows

A reader uses its own grant, bound Table definition and retained query reference.
The shared relational reader verifies successive rows and terminal coverage.
The caller closes the original query. These reads can run independently of the
Table service and its Queue.
