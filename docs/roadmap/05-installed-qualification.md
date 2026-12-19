# 5. Installed qualification and performance

[SDK roadmap](README.md) · **Status:** In Progress

## Outcome and scope

For one SDK commit and one Transit commit, show which installed applications
return correct results, recover from failure and meet measured resource budgets.
Start with the [existing Catalog and Query driver](../../tests/performance/sdk/README.md)
on Linux x86_64. Baseline shipped operations while the data bridge is in progress.
Add ordinary SQL, transactions, context and other kinds as their adapters land.

## Design

Use the [scenario catalog](../../tests/sdk/sdk.json) and
[consumer registry](../../tests/sdk/consumer_registry.py) for installed cases.
Compare public Zig, Python sync/async and Node first. Extend the same independent
[value and count oracle](../../tests/performance/sdk/workload.py) across supported
languages. Keep unsupported profiles visible. Raw send admission, a completed
Station turn, a committed mutation and terminal SQL delivery have different
completion criteria.

| Workload | Observations |
| --- | --- |
| Cold start | Separate installation, import, native load or port launch, open, authentication and first verified metadata. Count processes, threads, CPU, RSS and PSS. |
| Established calls | Metadata, empty, point, range and full reads, prepared calls where supported, single and batch writes with verified readback. Record first row, terminal time, counts and rows/bytes per second. |
| Conversion and streaming | Compare identical narrow, wide, nested and UTF-8 values through Zig, the ABI or port, and the language API. Attribute encoding, copies, allocation, GC and peak live bytes through multi-batch reads and early close. |
| Concurrency and recovery | Measure saturation, typed refusal, slow readers, control delay, cancel, joined close and idle traffic. Interrupt results, lose replies, restart callers and revoke grants. |

Keep exact snapshot acquisition and fresh retained reads separate. Follow the
[Transit M8 acquisition work](https://github.com/spoke-sh/transit/blob/main/docs/roadmap/08-gateway-architecture-and-protocol-ingress.md#r1c4a--give-fresh-sdk-reads-an-explicit-recoverable-lifecycle)
before exposing an ordinary fresh capture. Preserve conflicts and uncertain
release against the original pin. Never resample a failure on a newer cut.

## Delivery checklist

- [ ] Freeze the capability matrix, workload seed, schema, input sizes, batches,
  authentication, durability, maintenance, cache, filesystem and quotas. Record
  both revisions, release and definition, target, compiler, runtimes, native and
  installed hashes, warmups, repetitions and cleanup. Exclude credentials and
  application data from reports.
- [ ] Extend the [driver](../../tests/performance/sdk/run.py) and
  [report controls](../../tests/performance/sdk/test_report.py). Verify setup
  writes before timing reads. Bound verification memory. Retain every attempt
  and distinguish failed, incomplete, unsupported and unavailable measurements.
  Reject wrong values, missing terminals, duplicate or omitted calls, substituted
  APIs, mismatched inputs and unjoined shutdown.
- [ ] Run at least three alternating matched pairs with at least 50 steady
  samples per arm and case. Separate cold processes from persistent clients and
  diagnostic instrumentation from timing. Compare p50 and empirical p95.
  Use separate offered-load and tail campaigns for p99. Re-run both arms if
  timing or completion semantics change.
- [ ] Freeze per-case latency, throughput, memory, allocation and control budgets
  before optimization. Attribute one cost at a time to the shared client,
  serialization, conversion, validation, scheduling or language allocation.
  Take native changes upstream. Repeat affected correctness and recovery checks
  alongside measurements. Run report controls in CI and full timings on a
  controlled runner.

## Acceptance checklist

- [ ] Run [SDK checks and applicable installed lanes](../../tasks/ci.just) on
  isolated installs, including conformance, scripting, systems and managed
  consumers for shared changes. Run the real examples, interop ring, definition
  rejection and [fault schedules](../../tasks/test.just). Preserve C and C++,
  Erlang and Elixir, Go raw and its distinct Serving profile where affected.
- [ ] Compare all representative journeys in 1–4 with upstream domain and
  gateway evidence for the same Transit source and definition. Require verified
  originals, bounded lifetime, current rights, cancellation and cleanup. Preserve
  every affected raw, Station, Catalog and query consumer. Run changed release
  archives through the [release checks](../../README.md#qualification-and-release).
- [ ] Demonstrate bounded resident memory as retained data grows, including
  transport reserves, workers, pinned batches and language objects. Correlate
  upstream warmed allocation checks with measured bridge and host costs. Require
  frozen budgets for supported cases under default maintenance. Publish raw
  results, failures, skips, commands and profile limits with the tested pair.
  Update [language guides](../../sdks/README.md) and coordinate Transit handbook
  updates before claiming support.

## Delivered scope and evidence

The [initial campaign](https://github.com/spoke-sh/transit/blob/21fa4c15537f98a7bf2a8240b980bf161dc41cb6/docs/history/qualification/performance.md#executable-hashing-and-installed-sdk-measurement--2026-11-01)
and [integrated measurements](https://github.com/spoke-sh/transit/blob/21fa4c15537f98a7bf2a8240b980bf161dc41cb6/docs/history/qualification/performance.md#integrated-performance-measurement-packet--2026-11-01)
retain their original scope. At `a7d659b85`, 224 operations passed with
maintenance isolated. The default run stopped at an uncertain Python snapshot
release. [Validator and recovery measurements](https://github.com/spoke-sh/transit/blob/21fa4c15537f98a7bf2a8240b980bf161dc41cb6/docs/history/qualification/performance.md#sdk-validator-initialization-and-captured-read-recovery--2026-11-02)
show faster Node imports and first metadata with larger archives. The original
pin was released, but cause, exact-acquisition conflicts, full queries, allocation
attribution and numeric regression budgets remain open. These records predate
the [independent SDK release workflow](../../.github/workflows/release.yml).
