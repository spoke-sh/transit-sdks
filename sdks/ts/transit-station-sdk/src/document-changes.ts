import { Bridge } from "./bridge.ts";
import * as revisions from "./document-revision.ts";
import { expected, type DocumentDeclaration } from "./catalog-document.ts";
import { IncompatibleNative } from "@transit/client";
import { integer } from "@transit/client/internal";
import { validation } from "./validation.ts";
import { createHash } from "node:crypto";
import { Buffer } from "node:buffer";
import { isDeepStrictEqual } from "node:util";
import contract from "./contract.json" with { type: "json" };
import {
  checked,
  definition,
  digest,
  fromScope,
  interpretation,
  parseSaved,
  position,
  positive,
  type Position,
} from "./catalog.ts";
import { wide, nativeWide } from "./values.ts";
import type { BehaviorAction, CatalogAction, CatalogConfig, CatalogResult } from "./wire.ts";

type Action = Extract<BehaviorAction, { apply: unknown }>["apply"]["work"];
type Input = Extract<
  Extract<CatalogAction, { documents: unknown }>["documents"],
  { prepare_change: unknown }
>["prepare_change"];
type Output = Extract<CatalogResult, { documents: unknown }>["documents"];

export function bytes(value: Uint8Array): { base64: string } {
  if (!(value instanceof Uint8Array) || value.byteLength > 65536)
    throw new RangeError("Binary value exceeds its bound");
  return { base64: Buffer.from(value).toString("base64") };
}
export function decode(value: { base64: string }): Uint8Array {
  if (value.base64.length > 87384) throw new IncompatibleNative("Oversize encoded binary");
  const result = Buffer.from(value.base64, "base64");
  if (result.length > 65536 || result.toString("base64") !== value.base64)
    throw new IncompatibleNative("Invalid encoded binary");
  return new Uint8Array(result);
}
type WireLineage = Extract<Action, { document_mutation: unknown }>["document_mutation"]["lineage"];

export interface DocumentDot {
  readonly sequence: bigint;
  readonly replica: Uint8Array;
  readonly ordinal: number;
}
export type DocumentScalar =
  | { kind: "map" | "null_value" | "text" | "list" }
  | { kind: "signed" | "unsigned"; value: bigint }
  | { kind: "boolean"; value: boolean }
  | { kind: "float"; value: number }
  | { kind: "string"; value: string }
  | { kind: "binary"; value: Uint8Array };
type Change = Extract<Action, { document_change: unknown }>["document_change"]["change"];
type OrderedKind = Extract<Change, { ordered: unknown }>["ordered"]["nodes"][number]["kind"];
export type DocumentEdit =
  | {
      field: string;
      object?: DocumentDot;
      observed?: readonly DocumentDot[];
      value?: DocumentScalar;
    }
  | { object: DocumentDot; insert: { anchor?: DocumentDot; offset: number }; value: DocumentScalar }
  | {
      object: DocumentDot;
      set: DocumentDot;
      observed?: readonly DocumentDot[];
      value: DocumentScalar;
    }
  | { object: DocumentDot; erase: { span: DocumentDot; start: number; end: number } };
export type DocumentChange =
  | {
      kind: "merge";
      expected: revisions.RevisionPin;
      base: revisions.RevisionPin;
      left: revisions.RevisionPin;
      right: revisions.RevisionPin;
    }
  | {
      kind: "causal";
      replica: Uint8Array;
      sequence: bigint;
      edits: readonly DocumentEdit[];
    }
  | {
      kind: "ordered";
      nodes: readonly {
        depth: number;
        kind: OrderedKind;
        name?: string;
        value?: Uint8Array;
        span?: { part: bigint; start: bigint; end: bigint };
      }[];
      path?: readonly number[];
      parts?: readonly { id: bigint; content: Uint8Array }[];
    };
function dot(value?: DocumentDot) {
  if (value === undefined) return { sequence: "0", replica: "0".repeat(32), ordinal: 0 };
  if (!(value.replica instanceof Uint8Array) || value.replica.length !== 16)
    throw new TypeError("Invalid Document dot");
  return {
    sequence: wide(value.sequence).toString(),
    replica: Buffer.from(value.replica).toString("hex"),
    ordinal: integer(value.ordinal, "ordinal", 0, 65535),
  };
}
function scalar(
  value: DocumentScalar,
): NonNullable<Extract<Change, { causal: unknown }>["causal"]["edits"][number]["value"]> {
  switch (value.kind) {
    case "map":
      return { map: {} };
    case "list":
      return { list: {} };
    case "text":
      return { text: {} };
    case "null_value":
      return { null_value: {} };
    case "boolean":
      return { boolean: value.value };
    case "string":
      return { string: value.value };
    case "float":
      if (!Number.isFinite(value.value)) throw new TypeError("Invalid Document float");
      return { float: value.value };
    case "signed":
      return { signed: wide(value.value, true).toString() };
    case "unsigned":
      return { unsigned: wide(value.value).toString() };
    case "binary":
      return { binary: bytes(value.value) };
  }
}
function encodeEdit(
  edit: DocumentEdit,
): Extract<Change, { causal: unknown }>["causal"]["edits"][number] {
  const object = dot(edit.object);
  const observed = "observed" in edit ? (edit.observed ?? []).map((item) => dot(item)) : [];
  if ("field" in edit)
    return {
      object,
      field: edit.field,
      sequence: null,
      observed,
      value: edit.value === undefined ? null : scalar(edit.value),
    };
  if ("insert" in edit)
    return {
      object,
      field: "",
      sequence: {
        insert: {
          span: dot(edit.insert.anchor),
          offset: integer(edit.insert.offset, "anchor offset", 0, 0xffffffff),
        },
      },
      observed,
      value: scalar(edit.value),
    };
  if ("set" in edit)
    return {
      object,
      field: "",
      sequence: { set: dot(edit.set) },
      observed,
      value: scalar(edit.value),
    };
  const start = integer(edit.erase.start, "range start", 0, 0xffffffff);
  const end = integer(edit.erase.end, "range end", start + 1, 0xffffffff);
  return {
    object,
    field: "",
    sequence: { erase: { span: dot(edit.erase.span), start, end } },
    observed,
    value: null,
  };
}
function encodeChange(change: DocumentChange): Change {
  if (change.kind === "merge")
    return { merge: revisions.merge(change.expected, change.base, change.left, change.right) };
  if (change.kind === "causal")
    return {
      causal: {
        replica: documentId(change.replica),
        sequence: positive(change.sequence).toString(),
        edits: change.edits.map(encodeEdit),
      },
    };
  return {
    ordered: {
      path: (change.path ?? []).map((i) => integer(i, "child", 0, 0xffffffff)),
      parts: (change.parts ?? []).map((p) => ({
        id: positive(p.id).toString(),
        content: bytes(p.content),
      })),
      nodes: change.nodes.map((n) => ({
        depth: integer(n.depth, "depth", 0, 0xffffffff),
        kind: n.kind,
        name: n.name ?? "",
        value: bytes(n.value ?? new Uint8Array()),
        span:
          n.span === undefined
            ? null
            : {
                part: positive(n.span.part).toString(),
                start: wide(n.span.start).toString(),
                end: wide(n.span.end).toString(),
              },
      })),
    },
  };
}

export interface DocumentLineage {
  readonly profile: "causal_crdt" | "versioned";
  readonly mergeEpoch: bigint;
  readonly baseRevision: bigint;
  readonly parentRevision?: bigint;
  readonly replica?: { readonly identity: Uint8Array; readonly sequence: bigint };
  readonly rawSpan?: { readonly part: number; readonly start: number; readonly end: number };
}
export function documentId(value: Uint8Array): string {
  if (!(value instanceof Uint8Array) || value.length !== 16 || !value.some((byte) => byte !== 0))
    throw new TypeError("Invalid Document identity");
  return Buffer.from(value).toString("hex");
}
export function lineage(value: DocumentLineage): WireLineage {
  const epoch = positive(value.mergeEpoch).toString();
  const base = wide(value.baseRevision);
  const parent = value.parentRevision === undefined ? null : positive(value.parentRevision);
  if (
    (value.profile === "causal_crdt" && (parent !== null || !value.replica)) ||
    (parent !== null && (base === 0n || parent === base))
  )
    throw new TypeError("Invalid Document lineage");
  const replica = value.replica;
  const span = value.rawSpan;
  return {
    profile: value.profile,
    merge_epoch: epoch,
    base_revision: base.toString(),
    parent_revision: parent?.toString() ?? null,
    replica:
      replica === undefined
        ? null
        : {
            id: documentId(replica.identity),
            epoch,
            sequence: positive(replica.sequence).toString(),
            preceding_sequence: (replica.sequence - 1n).toString(),
          },
    raw_span:
      span === undefined
        ? null
        : {
            part_id: integer(span.part, "part", 1, 0xffffffff),
            byte_start: integer(span.start, "span start", 0, 0xffffffff),
            byte_end: integer(span.end, "span end", span.start, 0xffffffff),
          },
  };
}

export function decodedLineage(basis: WireLineage): DocumentLineage {
  const result: DocumentLineage = {
    profile: basis.profile,
    mergeEpoch: nativeWide(basis.merge_epoch),
    baseRevision: nativeWide(basis.base_revision),
    ...(basis.parent_revision === null
      ? {}
      : { parentRevision: nativeWide(basis.parent_revision) }),
    ...(basis.replica === null
      ? {}
      : {
          replica: {
            identity: Buffer.from(basis.replica.id, "hex"),
            sequence: nativeWide(basis.replica.sequence),
          },
        }),
    ...(basis.raw_span === null
      ? {}
      : {
          rawSpan: {
            part: basis.raw_span.part_id,
            start: basis.raw_span.byte_start,
            end: basis.raw_span.byte_end,
          },
        }),
  };
  if (!isDeepStrictEqual(basis, lineage(result)))
    throw new IncompatibleNative("Invalid native Document lineage");
  return result;
}

export interface Prepared {
  readonly document: Uint8Array;
  readonly lineage: DocumentLineage;
  readonly operations: number;
  readonly payload: Uint8Array;
}

export function request(
  document: Uint8Array,
  mergeEpoch: bigint,
  baseRevision: bigint,
  change: DocumentChange,
  byteLimit: number,
): Input {
  return {
    definition: contract.definition as Input["definition"],
    document: documentId(document),
    merge_epoch: positive(mergeEpoch).toString(),
    base_revision: wide(baseRevision).toString(),
    change: encodeChange(change),
    byte_limit: integer(byteLimit, "encoded change bytes", 1, 65536),
  };
}

export async function prepareDocument(
  document: Uint8Array,
  mergeEpoch: bigint,
  baseRevision: bigint,
  change: DocumentChange,
  options: { byteLimit?: number; nativeHost?: string } = {},
): Promise<Prepared> {
  const input = request(document, mergeEpoch, baseRevision, change, options.byteLimit ?? 65536);
  const bridge = await Bridge.local(options.nativeHost);
  try {
    const result = await bridge.documentCodec({ prepare: input });
    if (!("prepared" in result))
      throw new IncompatibleNative("Expected a prepared Document change");
    return prepared(input, { prepared_change: result.prepared });
  } finally {
    await bridge.close();
  }
}

export function prepared(input: Input, result: Output): Prepared {
  if (!("prepared_change" in result))
    throw new IncompatibleNative("Unexpected Document preparation result");
  const raw = result.prepared_change;
  const causal = "causal" in input.change ? input.change.causal : undefined;
  const parents =
    "merge" in input.change
      ? ([
          nativeWide(input.change.merge.left.through_revision),
          nativeWide(input.change.merge.right.through_revision),
        ] as const)
      : undefined;
  const basis: DocumentLineage = {
    ...(parents ? { parentRevision: parents[0] < parents[1] ? parents[0] : parents[1] } : {}),
    profile: causal ? "causal_crdt" : "versioned",
    mergeEpoch: nativeWide(input.merge_epoch),
    baseRevision: nativeWide(input.base_revision),
    ...(causal
      ? {
          replica: {
            identity: Uint8Array.from(Buffer.from(causal.replica, "hex")),
            sequence: nativeWide(causal.sequence),
          },
        }
      : {}),
  };
  const payload = decode(raw.payload);
  if (
    raw.definition !== input.definition ||
    raw.document !== input.document ||
    !isDeepStrictEqual(raw.lineage, lineage(basis)) ||
    raw.operations !== (causal?.edits.length ?? 1) ||
    !payload.length ||
    payload.length > input.byte_limit
  )
    throw new IncompatibleNative("Changed prepared Document input");
  return Object.freeze({
    document: Uint8Array.from(Buffer.from(input.document, "hex")),
    lineage: basis,
    operations: raw.operations,
    payload,
  });
}

type Connection = CatalogConfig["connection"];
type Data = Extract<
  Extract<CatalogAction, { documents: unknown }>["documents"],
  { data: unknown }
>["data"];
type Apply = Extract<Data, { apply: unknown }>["apply"];
type Work = Extract<Apply["work"], { mutation: unknown }>;
type Submitted = {
  connection: Connection;
  apply: { work: Work; payload: NonNullable<Apply["payload"]>; cancel_rows: false };
};
const originals = new WeakMap<Mutation, Submitted>();
export class Mutation {
  private constructor(saved: Submitted) {
    const work = saved.apply.work.mutation;
    const connection = saved.connection;
    const target = work.target.partition;
    definition(target.definition);
    interpretation(target.interpretation);
    fromScope(connection.scope);
    positive(nativeWide(connection.branch));
    integer(connection.principal, "principal", 0);
    integer(connection.audience, "audience", 1);
    if (connection.role !== null) integer(connection.role, "role", 0);
    const raw = decode(saved.apply.payload);
    if (
      !isDeepStrictEqual(target.interpretation.object.scope, connection.scope) ||
      target.interpretation.object.branch !== connection.branch ||
      !isDeepStrictEqual(work.operation.scope, connection.scope) ||
      work.operation.principal !== connection.principal ||
      !raw.length ||
      nativeWide(work.operation.operation) === 0n ||
      work.payload.bytes !== raw.length.toString() ||
      work.payload.sha256 !== createHash("sha256").update(raw).digest("hex")
    )
      throw new IncompatibleNative("Invalid saved Document mutation");
    decodedLineage(work.lineage);
    if (documentId(Buffer.from(work.target.document, "hex")) !== work.target.document)
      throw new IncompatibleNative("Invalid Document identity");
    originals.set(this, saved);
    Object.freeze(this);
  }
  static restore(text: string): Mutation {
    const raw = parseSaved(text);
    if (
      typeof raw !== "object" ||
      raw === null ||
      Object.keys(raw).length !== 2 ||
      !("connection" in raw) ||
      !("apply" in raw)
    )
      throw new IncompatibleNative("Invalid saved Document mutation");
    const apply = checked<Apply>(raw.apply, (value) => ({ documents: { data: { apply: value } } }));
    if (
      !("mutation" in apply.work) ||
      apply.cancel_rows !== false ||
      !apply.payload ||
      !validation.CatalogConfig!({ definition: contract.definition, connection: raw.connection })
    )
      throw new IncompatibleNative("Invalid saved Document mutation");
    return new Mutation({
      connection: raw.connection as Connection,
      apply: {
        work: { mutation: apply.work.mutation },
        payload: apply.payload,
        cancel_rows: false,
      },
    });
  }
  save(): string {
    return JSON.stringify(originals.get(this));
  }
}

export function bind(
  connection: Connection,
  declaration: DocumentDeclaration,
  partition: number,
  operation: bigint,
  change: Prepared,
): Mutation {
  if (
    declaration.retired ||
    declaration.policy.profile !== change.lineage.profile ||
    change.operations > declaration.limits.operationsPerChange ||
    change.payload.length > declaration.limits.changeBytes
  )
    throw new TypeError("Change outside the declared Document policy");
  const target = {
    partition: {
      definition: contract.definition,
      interpretation: expected(declaration.interpretation),
      partition: integer(partition, "partition", 0, declaration.policy.partitions - 1),
    },
    document: documentId(change.document),
  };
  const work = {
    mutation: {
      target,
      operation: {
        scope: connection.scope,
        principal: connection.principal,
        operation: positive(operation).toString(),
      },
      lineage: lineage(change.lineage),
      operations: integer(change.operations, "operations", 1, 65535),
      payload: {
        bytes: change.payload.length.toString(),
        sha256: createHash("sha256").update(change.payload).digest("hex"),
      },
    },
  };
  return Mutation.restore(
    JSON.stringify({
      connection,
      apply: { work, payload: bytes(change.payload), cancel_rows: false },
    }),
  );
}

export function action(connection: Connection, original: Mutation, inspect: boolean): Data {
  const saved = originals.get(original);
  if (!saved || !isDeepStrictEqual(saved.connection, connection))
    throw new TypeError("Foreign Document connection");
  return inspect
    ? { original: structuredClone(saved.apply.work) }
    : { apply: structuredClone(saved.apply) };
}

export type MutationResult =
  | { readonly kind: "recovering"; readonly examined: number; readonly position: Position }
  | {
      readonly kind: "accepted";
      readonly original: Mutation;
      readonly revision: bigint;
      readonly state: { readonly bytes: bigint; readonly sha256: string };
      readonly unresolvedConflicts: number;
      readonly position: Position;
    };
export function receipt(
  original: Mutation,
  result: Output,
  inspect: boolean,
): MutationResult | undefined {
  if (!("data" in result)) throw new IncompatibleNative("Unexpected Document result");
  const data = result.data;
  if ("recovering" in data) {
    const at = position(data.recovering.position);
    if (data.recovering.complete || !at.nextLsn)
      throw new IncompatibleNative("Invalid Document recovery progress");
    return {
      kind: "recovering",
      examined: integer(data.recovering.examined, "examined", 0, 64),
      position: at,
    };
  }
  if (!("receipt" in data)) throw new IncompatibleNative("Unexpected Document receipt");
  if (inspect && data.receipt === null) return undefined;
  if (!data.receipt || !("mutation" in data.receipt))
    throw new IncompatibleNative("Missing Document mutation receipt");
  const accepted = data.receipt.mutation;
  const work = originals.get(original)!.apply.work.mutation;
  const revision = positive(nativeWide(accepted.accepted_revision)),
    at = position(accepted.accepted);
  if (
    !isDeepStrictEqual(accepted.mutation, work) ||
    !at.nextLsn ||
    revision <= nativeWide(work.lineage.base_revision) ||
    (work.lineage.parent_revision !== null && revision <= nativeWide(work.lineage.parent_revision))
  )
    throw new IncompatibleNative("Changed Document mutation receipt");
  return Object.freeze({
    kind: "accepted",
    original,
    revision,
    state: {
      bytes: positive(nativeWide(accepted.state.bytes)),
      sha256: digest(accepted.state.sha256),
    },
    unresolvedConflicts: integer(accepted.unresolved_conflicts, "conflicts", 0, 65535),
    position: at,
  });
}
