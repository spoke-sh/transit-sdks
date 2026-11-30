// Point pins retain the exact work, connection and revision across host replacement.
import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { Buffer } from "node:buffer";
import { IncompatibleNative } from "@transit/client";
import { integer } from "@transit/client/internal";
import contract from "./contract.json" with { type: "json" };
import {
  checked,
  type Position,
  definition,
  digest,
  interpretation,
  nativeWide,
  parseSaved,
  position,
  positive,
} from "./catalog.ts";
import { expected, type DocumentDeclaration } from "./catalog-document.ts";
import { documentId, decode, decodedLineage } from "./document-changes.ts";
import { validation } from "./validation.ts";
import type { CatalogAction, CatalogConfig, CatalogResult } from "./wire.ts";

type Field<T, K extends PropertyKey> = Extract<T, Record<K, unknown>>[K];
type Connection = CatalogConfig["connection"];
type Data = Field<Field<CatalogAction, "documents">, "data">;
type Output = Field<Field<CatalogResult, "documents">, "data">;
type Read = Field<Data, "accepted_change">;
type Cut = Read["cut"];
type Request = Read["request"];
type Target = Request["target"];
type Owner = Request["operation"];
type Release = Field<Field<Data, "original">, "read_release">;
type Work = { read: Request } | { read_release: Release };
type DocumentResult = Field<CatalogResult, "documents">;

function invalid(label: string): never {
  throw new IncompatibleNative(label);
}
function checkTarget(target: Target, connection: Connection) {
  definition(target.partition.definition);
  const obj = target.partition.interpretation.object;
  interpretation(target.partition.interpretation);
  if (
    !same(obj.scope, connection.scope) ||
    obj.branch !== connection.branch ||
    documentId(Buffer.from(target.document, "hex")) !== target.document
  )
    invalid("Foreign Document target");
}
function owner(id: bigint, connection: Connection): Owner {
  return {
    scope: connection.scope,
    principal: connection.principal,
    operation: positive(id).toString(),
  };
}
function target(
  entry: DocumentDeclaration,
  partition: number,
  document: Uint8Array,
  connection: Connection,
): Target {
  if (entry.retired) throw new TypeError("Retired Document declaration");
  const selection = {
    partition: {
      definition: contract.definition as Target["partition"]["definition"],
      interpretation: expected(entry.interpretation),
      partition: integer(partition, "partition", 0, entry.policy.partitions - 1),
    },
    document: documentId(document),
  };
  checkTarget(selection, connection);
  return selection;
}
function request(value: Request, connection: Connection) {
  checkTarget(value.target, connection);
  if (
    value.from_revision !== value.through_revision ||
    nativeWide(value.from_revision) === 0n ||
    !same(value.operation, owner(nativeWide(value.operation.operation), connection)) ||
    (value.expected !== null && position(value.expected).nextLsn === 0n) ||
    value.max_steps < 1 ||
    value.max_bytes < 1 ||
    value.collection !== null
  )
    invalid("Invalid point-in-time Document read");
}
function saved(text: string, field: "work" | "receipt") {
  const value = parseSaved(text);
  if (
    value === null ||
    typeof value !== "object" ||
    Object.keys(value).length !== 2 ||
    !("connection" in value) ||
    !(field in value) ||
    !validation.CatalogConfig!({ definition: contract.definition, connection: value.connection })
  )
    invalid("Invalid saved Document read");
  return {
    connection: value.connection as Connection,
    value: (value as Record<string, unknown>)[field],
  };
}
const originals = new WeakMap<RevisionOperation, { connection: Connection; work: Work }>();
export class RevisionOperation {
  private constructor(connection: Connection, work: Work) {
    if ("read" in work) request(work.read, connection);
    else {
      const release = work.read_release;
      checkTarget(release.target, connection);
      const original = release.read.owner;
      if (
        !same(owner(nativeWide(release.operation.operation), connection), release.operation) ||
        !same(owner(nativeWide(original.operation), connection), original) ||
        original.operation === release.operation.operation ||
        !nativeWide(release.read.source.bytes)
      )
        invalid("Invalid Document release operation");
      digest(release.read.source.sha256);
    }
    originals.set(this, { connection, work });
    Object.freeze(this);
  }
  static restore(text: string): RevisionOperation {
    const item = saved(text, "work");
    const work = checked<Work>(item.value, (original) => ({ documents: { data: { original } } }));
    if (!("read" in work || "read_release" in work)) invalid("Unexpected Document operation");
    return new RevisionOperation(item.connection, work);
  }
  save(): string {
    return JSON.stringify(originals.get(this));
  }
}
function historical(target: Target, current: Target) {
  const a = target.partition.interpretation,
    b = current.partition.interpretation;
  return (
    target.document === current.document &&
    target.partition.definition === current.partition.definition &&
    target.partition.partition === current.partition.partition &&
    same(a.object, b.object) &&
    (nativeWide(a.revision) < nativeWide(b.revision) || same(a, b))
  );
}
function cut(value: Cut, selected: Target) {
  if (
    !historical(value.target, selected) ||
    nativeWide(value.retained_from) > nativeWide(value.accepted_revision) ||
    !nativeWide(value.accepted.next_lsn)
  )
    invalid("Document cut outside the selected history");
  return Object.freeze({
    document: Uint8Array.from(Buffer.from(value.target.document, "hex")),
    interpretation: interpretation(value.target.partition.interpretation),
    partition: value.target.partition.partition,
    mergeEpoch: positive(nativeWide(value.merge_epoch)),
    retainedFrom: positive(nativeWide(value.retained_from)),
    revision: positive(nativeWide(value.accepted_revision)),
    position: position(value.accepted),
    state: { bytes: positive(nativeWide(value.state.bytes)), sha256: digest(value.state.sha256) },
  });
}
const pins = new WeakMap<RevisionPin, { connection: Connection; receipt: Read }>();
export class RevisionPin {
  private constructor(connection: Connection, receipt: Read) {
    request(receipt.request, connection);
    const at = cut(receipt.cut, receipt.request.target);
    const revision = nativeWide(receipt.through_revision);
    if (
      receipt.through_revision !== receipt.request.from_revision ||
      revision < at.retainedFrom ||
      revision > at.revision ||
      (receipt.request.expected !== null &&
        !same(receipt.request.expected, receipt.cut.accepted)) ||
      receipt.cut.accepted.partition !== receipt.accepted.partition ||
      nativeWide(receipt.accepted.next_lsn) <= at.position.nextLsn ||
      !nativeWide(receipt.source.bytes)
    )
      invalid("Changed Document revision pin");
    digest(receipt.source.sha256);
    pins.set(this, { connection, receipt });
    Object.freeze(this);
  }
  get cut() {
    const value = pins.get(this)!.receipt;
    return cut(value.cut, value.request.target);
  }
  static restore(text: string): RevisionPin {
    const item = saved(text, "receipt");
    return new RevisionPin(
      item.connection,
      checked<Read>(item.value, (accepted_change) => ({
        documents: { data: { accepted_change } },
      })),
    );
  }
  save(): string {
    return JSON.stringify(pins.get(this));
  }
}
export function prepare(
  connection: Connection,
  entry: DocumentDeclaration,
  partition: number,
  document: Uint8Array,
  revision: bigint,
  operation: bigint,
  budget: { maxSteps: number; maxBytes: number },
  frontier?: Position,
) {
  const selected = positive(revision).toString();
  return RevisionOperation.restore(
    JSON.stringify({
      connection,
      work: {
        read: {
          target: target(entry, partition, document, connection),
          operation: owner(operation, connection),
          from_revision: selected,
          through_revision: selected,
          expected:
            frontier === undefined
              ? null
              : {
                  partition: positive(frontier.partition).toString(),
                  next_lsn: positive(frontier.nextLsn).toString(),
                },
          max_steps: integer(budget.maxSteps, "read steps", 1, 0xffffffff),
          max_bytes: integer(budget.maxBytes, "read bytes", 1, 0xffffffff),
          collection: null,
        },
      },
    }),
  );
}
export function pinned(pin: RevisionPin, connection: Connection): Read {
  const value = pins.get(pin);
  if (!value || !same(connection, value.connection)) throw new TypeError("Foreign Document pin");
  return structuredClone(value.receipt);
}
export function merge(
  expected: RevisionPin,
  base: RevisionPin,
  left: RevisionPin,
  right: RevisionPin,
) {
  const value = pins.get(expected);
  if (!value) throw new TypeError("Expected a Document head pin");
  return {
    expected: structuredClone(value.receipt.cut),
    base: pinned(base, value.connection),
    left: pinned(left, value.connection),
    right: pinned(right, value.connection),
  };
}
export function release(connection: Connection, pin: RevisionPin, operation: bigint) {
  const read = pinned(pin, connection);
  return RevisionOperation.restore(
    JSON.stringify({
      connection,
      work: {
        read_release: {
          target: read.request.target,
          operation: owner(operation, connection),
          read: { owner: read.request.operation, source: read.source },
        },
      },
    }),
  );
}
export function action(
  connection: Connection,
  original: RevisionOperation,
  inspect: boolean,
): Data {
  const value = originals.get(original);
  if (!value || !same(value.connection, connection))
    throw new TypeError("Foreign Document operation");
  const work = structuredClone(value.work);
  return inspect ? { original: work } : { apply: { work, payload: null, cancel_rows: false } };
}
function data(result: DocumentResult): Output {
  if (!("data" in result)) invalid("Unexpected Document result");
  return result.data;
}
function recovering(result: Field<Output, "recovering">) {
  if (result.complete || !nativeWide(result.position.next_lsn))
    invalid("Invalid Document recovery progress");
  return {
    kind: "recovering" as const,
    examined: integer(result.examined, "examined", 0, 64),
    position: position(result.position),
  };
}
export function receipt(original: RevisionOperation, result: DocumentResult, inspect: boolean) {
  const value = originals.get(original)!;
  const response = data(result);
  if ("recovering" in response) return recovering(response.recovering);
  if (!("receipt" in response)) invalid("Missing Document receipt");
  if (!response.receipt && inspect) return undefined;
  const found = response.receipt;
  if (found && "read" in value.work && "read" in found && same(value.work.read, found.read.request))
    return {
      kind: "acquired" as const,
      pin: RevisionPin.restore(
        JSON.stringify({ connection: value.connection, receipt: found.read }),
      ),
    };
  if (
    found &&
    "read_release" in value.work &&
    "read_release" in found &&
    same(value.work.read_release, found.read_release.release) &&
    nativeWide(found.read_release.accepted.next_lsn)
  )
    return { kind: "released" as const, position: position(found.read_release.accepted) };
  return invalid("Changed Document revision receipt");
}
export function accepted(pin: RevisionPin, result: DocumentResult) {
  const response = data(result);
  if ("recovering" in response) return recovering(response.recovering);
  if (!("accepted_change" in response)) invalid("Missing accepted Document change");
  const original = pins.get(pin)!.receipt,
    value = response.accepted_change;
  const current = pin.cut,
    revision = nativeWide(original.through_revision);
  if ("checkpoint" in value) {
    const cp = cut(value.checkpoint, original.request.target);
    if (
      cp.revision !== revision ||
      cp.mergeEpoch < 2n ||
      cp.mergeEpoch > current.mergeEpoch ||
      cp.position.partition !== current.position.partition ||
      cp.position.nextLsn > current.position.nextLsn ||
      (revision === current.revision && !same(value.checkpoint, original.cut))
    )
      invalid("Foreign Document checkpoint");
    return { kind: "checkpoint" as const, cut: cp };
  }
  const found = value.mutation.receipt,
    work = found.mutation,
    payload = decode(value.mutation.payload);
  const lineage = decodedLineage(work.lineage);
  if (
    !historical(work.target, original.cut.target) ||
    !same(work.operation.scope, original.request.operation.scope) ||
    found.accepted_revision !== original.through_revision ||
    lineage.baseRevision >= revision ||
    lineage.mergeEpoch > current.mergeEpoch ||
    !nativeWide(found.accepted.next_lsn) ||
    found.accepted.partition !== original.cut.accepted.partition ||
    nativeWide(found.accepted.next_lsn) > current.position.nextLsn ||
    (revision === current.revision && !same(found.state, original.cut.state)) ||
    !payload.length ||
    payload.length > original.request.max_bytes ||
    work.payload.bytes !== String(payload.length) ||
    work.payload.sha256 !== createHash("sha256").update(payload).digest("hex")
  )
    invalid("Changed accepted Document mutation");
  return {
    kind: "mutation" as const,
    revision,
    operation: positive(nativeWide(work.operation.operation)),
    principal: work.operation.principal,
    position: position(found.accepted),
    state: { bytes: positive(nativeWide(found.state.bytes)), sha256: digest(found.state.sha256) },
    unresolvedConflicts: integer(found.unresolved_conflicts, "conflicts", 0, 65535),
    lineage,
    payload,
  };
}
type Sync = Field<Data, "resynchronize">;
export function replica(
  connection: Connection,
  entry: DocumentDeclaration,
  partition: number,
  document: Uint8Array,
  id: Uint8Array,
): Sync {
  return { target: target(entry, partition, document, connection), replica: documentId(id) };
}
export function resynchronized(selection: Sync, result: DocumentResult) {
  const response = data(result);
  if ("recovering" in response) return recovering(response.recovering);
  if (!("resynchronize" in response)) invalid("Missing Document replica progress");
  const value = response.resynchronize;
  if (!same(value.target, selection.target) || value.replica !== selection.replica)
    invalid("Foreign Document replica");
  const at = position(value.observed),
    seen = value.head;
  if (!at.nextLsn) invalid("Missing Document observation position");
  const live = seen && "live" in seen ? seen.live : undefined;
  const deleted = seen && "deleted" in seen ? seen.deleted : undefined;
  const basis = live?.cut ?? deleted?.previous,
    head = basis ? cut(basis, selection.target) : undefined;
  if (head && (head.position.partition !== at.partition || head.position.nextLsn > at.nextLsn))
    invalid("Future Document head");
  if (
    head &&
    deleted &&
    (nativeWide(deleted.deleted_revision) !== head.revision + 1n ||
      deleted.accepted.partition !== value.observed.partition ||
      nativeWide(deleted.accepted.next_lsn) <= head.position.nextLsn ||
      nativeWide(deleted.accepted.next_lsn) > at.nextLsn)
  )
    invalid("Changed Document tombstone");
  const prior = value.predecessor;
  if (
    prior &&
    (!live ||
      !historical(prior.target, selection.target) ||
      prior.replica.id !== selection.replica ||
      prior.replica.epoch !== live.cut.merge_epoch ||
      nativeWide(prior.replica.preceding_sequence) + 1n !== nativeWide(prior.replica.sequence) ||
      nativeWide(prior.discarded_through) > nativeWide(prior.replica.sequence))
  )
    invalid("Foreign Document predecessor");
  return {
    kind: "observed" as const,
    replica: Uint8Array.from(Buffer.from(value.replica, "hex")),
    head,
    deletedRevision: deleted ? nativeWide(deleted.deleted_revision) : undefined,
    unresolvedConflicts: live?.unresolved_conflicts,
    position: at,
    predecessor: prior
      ? {
          principal: nativeWide(prior.principal),
          sequence: nativeWide(prior.replica.sequence),
          discardedThrough: nativeWide(prior.discarded_through),
        }
      : undefined,
  };
}
