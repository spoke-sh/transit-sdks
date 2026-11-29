import { IncompatibleNative } from "@transit/client";
import { integer } from "@transit/client/internal";
import { Buffer } from "node:buffer";
import { isDeepStrictEqual } from "node:util";
import contract from "./contract.json" with { type: "json" };
import { positive } from "./catalog.ts";
import { wide, nativeWide } from "./values.ts";
import type { BehaviorAction, CatalogAction, CatalogResult } from "./wire.ts";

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
  | { kind: "map" | "null_value" }
  | { kind: "signed" | "unsigned"; value: bigint }
  | { kind: "boolean"; value: boolean }
  | { kind: "float"; value: number }
  | { kind: "string"; value: string }
  | { kind: "binary"; value: Uint8Array };
type Change = Extract<Action, { document_change: unknown }>["document_change"]["change"];
type OrderedKind = Extract<Change, { ordered: unknown }>["ordered"]["nodes"][number]["kind"];
export type DocumentChange =
  | {
      kind: "causal";
      replica: Uint8Array;
      sequence: bigint;
      edits: readonly {
        object?: DocumentDot;
        observed?: readonly DocumentDot[];
        field: string;
        value?: DocumentScalar;
      }[];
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
function encodeChange(change: DocumentChange): Change {
  if (change.kind === "causal")
    return {
      causal: {
        replica: documentId(change.replica),
        sequence: positive(change.sequence).toString(),
        edits: change.edits.map((e) => ({
          object: dot(e.object),
          field: e.field,
          observed: (e.observed ?? []).map((d) => dot(d)),
          value: e.value === undefined ? null : scalar(e.value),
        })),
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

export function prepared(input: Input, result: Output): Prepared {
  if (!("prepared_change" in result))
    throw new IncompatibleNative("Unexpected Document preparation result");
  const raw = result.prepared_change;
  const causal = "causal" in input.change ? input.change.causal : undefined;
  const basis: DocumentLineage = {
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
