# SDK roadmap

An application should be able to declare a Table, write typed values, read a
bounded result and recover the original transaction after losing its commit
reply. Start with the public Zig SDK, Python sync and async clients, and
TypeScript on Node. An ordinary data application should run without Station.
The [language guides](../../sdks/README.md) describe what works today.

## Milestone sequence

| Order | Milestone | Status | Next dependency |
| --- | --- | --- | --- |
| 1 | [Language contracts and independent packages](01-language-contracts-and-packages.md) | In Progress | Inventory current packages and review the upstream data ABI and port before migration. |
| 2 | [Direct calls and original-operation recovery](02-direct-calls-and-recovery.md) | In Progress | Use the shared context, bounded settlement and durable recovery hooks for each operation. |
| 3 | [Bounded SQL results and transactions](03-results-and-transactions.md) | In Progress | Bind the shared SQL reader and transaction handles through the ownership rules in 1–2. |
| 4 | [KV, Streams, Queues and Documents](04-data-facets.md) | Planned | Extend 1–2 per qualified data kind. Mixed work also needs 3 and a qualified participant. |
| 5 | [Installed qualification and performance](05-installed-qualification.md) | In Progress | Baseline shipped operations now. Close the representative matrix after 1–4. |

In Progress means a component or earlier profile exists and acceptance remains
open. Planned work awaits the stated handoff. Each milestone lists the checks
needed for its own exit. The first installed checkpoint covers Tables, finite
SQL and a two-Table transaction with an outbox row. Other kinds can proceed
independently as their owners qualify them. A Table-only run leaves 4 and 5 open.

## Handoff from Transit

The [original Transit M9](https://github.com/spoke-sh/transit/blob/21fa4c15537f98a7bf2a8240b980bf161dc41cb6/docs/roadmap/09-client-foundation-and-language-apis.md)
records the P0–P8 decisions, failures and scope before this transfer.
[Transit M9](https://github.com/spoke-sh/transit/blob/main/docs/roadmap/09-client-foundation-and-language-apis.md)
retains the shared Zig clients, signed protocol, native ABI, host processes,
domain recovery and upstream proofs. This repository owns public APIs, language
scheduling, generated package resources, distribution, examples and installed
consumers. Transit can build without this checkout.

| Original work | What the SDK milestones deliver |
| --- | --- |
| P0 contracts and baseline | 1 reviews the operation and language matrix. 5 measures existing installed clients. |
| P1 ownership and P3 bindings | 1 consumes upstream types and bridges once and verifies package and load independence. |
| P2 context and P4 settlement | 2 exposes scoped handles, bounded admission, original evidence and joined disposal. |
| P5 results and transactions | 3 maps verified completion, provisional work and original decisions into each language. |
| P6 representative clients and affected cutover | 1–3 deliver the first journeys. 5 checks every affected existing consumer on the same pair. |
| P7 data integration | 4 adds per-kind journeys, recovery and transaction fencing. |
| P8 acceptance | 5 records correctness, faults, resources and supported profiles for the tested pair. |

The planning source above is independent of the runtime selected in
[flake.lock](../../flake.lock). Use the [build and release workflow](../../README.md)
to identify both commits, the Transit release identity and the shared definition.
[Extraction history](../../MIGRATION.md) records the original move. Advancing a
pin or publishing a package requires its own evidence.

[Transit M23](https://github.com/spoke-sh/transit/blob/main/docs/roadmap/23-service-and-sdk-coverage.md)
coordinates broader service, language and platform coverage. Add each SDK
adapter and its installed cases here as that profile becomes executable.
[Transit M36](https://github.com/spoke-sh/transit/blob/main/docs/roadmap/36-programming-model.md)
coordinates complete mixed programs with durable subscriptions, recorded effects,
typed Station calls and handlers. Neither expansion delays migration of an
existing consumer affected by a contract change. Board and its browser clients
stay with Transit.
