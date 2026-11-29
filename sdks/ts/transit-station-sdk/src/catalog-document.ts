// Typed Document declarations use the same signed catalog handle as Tables.
import { IncompatibleNative } from "@transit/client";
import { integer } from "@transit/client/internal";
import { isDeepStrictEqual } from "node:util";
import type { CatalogAction, CatalogConfig, CatalogResult } from "./wire.ts";
import {
  checked,
  definition,
  digest,
  fromScope,
  interpretation,
  name,
  nativeWide,
  parseSaved,
  position,
  positive,
  schemaValue,
  schemaWire,
  scope,
} from "./catalog.ts";
import type { Identity, Interpretation, Position, Schema } from "./catalog.ts";

type Input = Extract<CatalogAction, { documents: unknown }>["documents"];
type Output = Extract<CatalogResult, { documents: unknown }>["documents"];
type Field<T, K extends PropertyKey> = Extract<T, Record<K, unknown>>[K];
type Saved = Field<Input, "admit">;
type Selection = Field<Input, "prepare">["action"];
type Create = Field<Selection, "create">;
type Entry = NonNullable<Field<Output, "lookup">>["declaration"];
type NativeOperation = NonNullable<Field<Output, "operation">>;
type Connection = CatalogConfig["connection"];

export interface DocumentPolicy {
  readonly partitions: number;
  readonly keyColumn?: bigint;
  readonly representation?: "tree" | "sql_row";
  readonly profile: "versioned" | "causal_crdt";
  readonly frequentPathThreshold: number;
  readonly maxShreddedColumns: number;
  readonly defaultCollation: "utf8_binary" | "ascii_ci" | "ebcdic_cp037";
  readonly maxAgeMs?: bigint;
  readonly mergeWindowRevisions?: bigint;
}
export interface DocumentLimits {
  readonly changeBytes: number;
  readonly operationsPerChange: number;
  readonly pathDepth: number;
  readonly readSteps: number;
  readonly readBytes: number;
  readonly unresolvedConflicts: number;
}
export type DocumentChange =
  | {
      readonly kind: "create";
      readonly owner: number;
      readonly schema: Schema;
      readonly policy: DocumentPolicy;
      readonly limits: DocumentLimits;
    }
  | {
      readonly kind: "alter";
      readonly expected: Interpretation;
      readonly policy: DocumentPolicy;
      readonly limits: DocumentLimits;
    }
  | { readonly kind: "rename"; readonly expected: Interpretation; readonly name: string }
  | { readonly kind: "drop"; readonly expected: Interpretation };
function configuration(value: DocumentPolicy): Create["configuration"] {
  const optional = (n: bigint | undefined) => (n === undefined ? null : positive(n).toString());
  return {
    partitioning: {
      count: integer(value.partitions, "partition count", 1, 0xffffffff),
      key_column: optional(value.keyColumn),
      hash: "sha256_64",
    },
    representation: value.representation ?? "tree",
    profile: value.profile,
    shredding: {
      frequent_path_threshold: integer(value.frequentPathThreshold, "path threshold", 1, 4096),
      max_shredded_columns: integer(value.maxShreddedColumns, "shredded columns", 1, 256),
      default_collation: value.defaultCollation,
    },
    retention: {
      max_age_ms: optional(value.maxAgeMs),
      merge_window_revisions: optional(value.mergeWindowRevisions),
    },
  };
}
function limits(value: DocumentLimits): Create["limits"] {
  return {
    change_bytes: integer(value.changeBytes, "change bytes", 1, 0xffffffff),
    operations_per_change: integer(value.operationsPerChange, "operations per change", 1, 65535),
    path_depth: integer(value.pathDepth, "path depth", 1, 65535),
    read_steps: integer(value.readSteps, "read steps", 1, 0xffffffff),
    read_bytes: integer(value.readBytes, "read bytes", 1, 0xffffffff),
    unresolved_conflicts: integer(value.unresolvedConflicts, "unresolved conflicts", 1, 65535),
  };
}
export function expected(
  value: Interpretation,
): NonNullable<Saved["binding"]["expected_definition"]> {
  return {
    object: {
      scope: scope(value.object.scope),
      branch: positive(value.object.branch).toString(),
      object: positive(value.object.objectId).toString(),
    },
    revision: positive(value.revision).toString(),
    digest: digest(value.digest),
  };
}
export function declarationAction(value: DocumentChange): Selection {
  switch (value.kind) {
    case "create":
      return {
        create: {
          owner: integer(value.owner, "owner", 0),
          schema: schemaWire(value.schema),
          configuration: configuration(value.policy),
          limits: limits(value.limits),
        },
      };
    case "alter":
      return {
        alter: {
          expected: expected(value.expected),
          configuration: configuration(value.policy),
          limits: limits(value.limits),
        },
      };
    case "rename":
      return { rename: { expected: expected(value.expected), name: name(value.name) } };
    case "drop":
      return { drop: expected(value.expected) };
  }
}
const originals = new WeakMap<DocumentOriginal, Saved>();
export class DocumentOriginal {
  private constructor(value: Saved) {
    const binding = value.binding;
    definition(value.definition);
    definition(binding.definition);
    const previous = binding.expected_definition;
    if (
      !isDeepStrictEqual(binding.identity.scope, value.connection.scope) ||
      binding.identity.principal !== value.connection.principal ||
      !isDeepStrictEqual(binding.target.scope, value.connection.scope) ||
      binding.target.branch !== value.connection.branch ||
      !["create", "alter", "rename", "drop"].includes(binding.action) ||
      binding.expected_data !== null ||
      (previous === null) !== (binding.action === "create") ||
      (previous !== null && !isDeepStrictEqual(previous.object, binding.target)) ||
      !value.original.base64 ||
      Buffer.from(value.original.base64, "base64").toString("base64") !== value.original.base64
    )
      throw new IncompatibleNative("Invalid saved Document declaration");
    positive(nativeWide(binding.identity.operation));
    positive(nativeWide(binding.target.object));
    positive(nativeWide(binding.target.branch));
    fromScope(value.connection.scope);
    digest(binding.intent);
    if (previous !== null) interpretation(previous);
    originals.set(this, value);
    Object.freeze(this);
  }
  static restore(text: string): DocumentOriginal {
    return new DocumentOriginal(
      checked<Saved>(parseSaved(text), (admit) => ({ documents: { admit } })),
    );
  }
  save(): string {
    return JSON.stringify(originals.get(this));
  }
}
export function documentSaved(value: DocumentOriginal, connection: Connection): Saved {
  const saved = originals.get(value);
  if (!saved || !isDeepStrictEqual(saved.connection, connection))
    throw new TypeError("Foreign Document connection");
  return structuredClone(saved);
}
export function documentPrepared(
  result: Output,
  connection: Connection,
  identity: Identity,
  change: DocumentChange,
): DocumentOriginal {
  if (!("prepared" in result))
    throw new IncompatibleNative("Missing prepared Document declaration");
  const original = DocumentOriginal.restore(JSON.stringify(result.prepared));
  const binding = documentSaved(original, connection).binding;
  const obj = change.kind === "create" ? change.schema.objectId : change.expected.object.objectId;
  if (
    binding.action !== change.kind ||
    nativeWide(binding.identity.operation) !== identity.operation ||
    nativeWide(binding.target.object) !== obj ||
    !isDeepStrictEqual(
      binding.expected_definition,
      change.kind === "create" ? null : expected(change.expected),
    )
  )
    throw new IncompatibleNative("Preparation changed the Document operation");
  return original;
}

export interface DocumentDeclaration {
  readonly namespace: number;
  readonly name: string;
  readonly authorization: number;
  readonly interpretation: Interpretation;
  readonly policy: DocumentPolicy;
  readonly limits: DocumentLimits;
  readonly retired: boolean;
  readonly firstPartition: bigint;
}
function declaration(value: Entry): DocumentDeclaration {
  const current = value.stored.declaration,
    seed = value.seed.declaration;
  definition(current.definition);
  definition(seed.definition);
  if (
    seed.interpretation.revision !== "1" ||
    value.seed.retired ||
    seed.interpretation.digest !== value.seed.content.sha256 ||
    current.interpretation.digest !== value.stored.content.sha256 ||
    current.configuration.representation !== seed.configuration.representation ||
    !isDeepStrictEqual(current.interpretation.object, seed.interpretation.object) ||
    !isDeepStrictEqual(value.initialization.scope, seed.interpretation.object.scope) ||
    !isDeepStrictEqual(current.configuration.partitioning, seed.configuration.partitioning) ||
    current.configuration.profile !== seed.configuration.profile ||
    current.configuration.shredding.default_collation !==
      seed.configuration.shredding.default_collation ||
    (current.interpretation.revision === "1" && !isDeepStrictEqual(value.seed, value.stored))
  )
    throw new IncompatibleNative("Document declaration changed its genesis");
  const { partitioning, representation, profile, shredding, retention } = current.configuration;
  const policy: DocumentPolicy = Object.freeze({
    partitions: partitioning.count,
    ...(partitioning.key_column === null ? {} : { keyColumn: nativeWide(partitioning.key_column) }),
    representation,
    profile,
    frequentPathThreshold: shredding.frequent_path_threshold,
    maxShreddedColumns: shredding.max_shredded_columns,
    defaultCollation: shredding.default_collation,
    ...(retention.max_age_ms === null ? {} : { maxAgeMs: nativeWide(retention.max_age_ms) }),
    ...(retention.merge_window_revisions === null
      ? {}
      : { mergeWindowRevisions: nativeWide(retention.merge_window_revisions) }),
  });
  const l = current.limits;
  const bounds = Object.freeze({
    changeBytes: l.change_bytes,
    operationsPerChange: l.operations_per_change,
    pathDepth: l.path_depth,
    readSteps: l.read_steps,
    readBytes: l.read_bytes,
    unresolvedConflicts: l.unresolved_conflicts,
  });
  limits(bounds);
  configuration(policy);
  return Object.freeze({
    namespace: value.namespace,
    name: name(value.name),
    authorization: value.authorization,
    interpretation: interpretation(current.interpretation),
    policy,
    limits: bounds,
    retired: value.stored.retired,
    firstPartition: positive(nativeWide(value.first_partition)),
  });
}
export interface DocumentMetadata {
  readonly declaration: DocumentDeclaration;
  readonly schema: Schema;
}
export function documentLookup(
  result: Output,
  connection: Connection,
  namespace: number,
  selected: string,
): DocumentMetadata | undefined {
  if (!("lookup" in result)) throw new IncompatibleNative("Missing Document metadata");
  if (result.lookup === null) return undefined;
  const { schema, declaration: entry } = result.lookup;
  const obj = entry.stored.declaration.interpretation.object;
  if (
    entry.namespace !== namespace ||
    entry.name !== selected ||
    schema.object !== obj.object ||
    !isDeepStrictEqual(obj.scope, connection.scope) ||
    obj.branch !== connection.branch
  )
    throw new IncompatibleNative("Lookup changed the requested Document");
  return Object.freeze({ schema: schemaValue(schema), declaration: declaration(entry) });
}
export interface DocumentOperation {
  readonly phase: NativeOperation["phase"];
  readonly reason: NativeOperation["reason"];
  readonly position: Position;
  readonly partitionCount: number;
  readonly initialized: number;
  readonly resulting?: DocumentDeclaration;
}
export function documentOperation(
  result: Output,
  saved: Saved,
  inspect: boolean,
): DocumentOperation | undefined {
  if (!("operation" in result)) throw new IncompatibleNative("Missing Document operation");
  const op = result.operation;
  if (op === null && inspect) return undefined;
  if (
    op === null ||
    !isDeepStrictEqual(op.binding, saved.binding) ||
    op.initialized > op.partition_count ||
    (op.phase === "complete" &&
      (op.resulting === null ||
        (op.binding.action === "create" && op.initialized !== op.partition_count))) ||
    (op.reason !== "none") !== (op.phase === "rejected") ||
    (op.resulting !== null &&
      (!isDeepStrictEqual(
        op.resulting.stored.declaration.interpretation.object,
        saved.binding.target,
      ) ||
        op.resulting.namespace !== op.namespace ||
        op.resulting.name !== op.name))
  )
    throw new IncompatibleNative("Changed Document operation");
  return Object.freeze({
    phase: op.phase,
    reason: op.reason,
    position: position(op.position),
    partitionCount: op.partition_count,
    initialized: op.initialized,
    ...(op.resulting === null ? {} : { resulting: declaration(op.resulting) }),
  });
}
export interface DocumentPreview {
  readonly position: Position;
  readonly reason: NativeOperation["reason"];
  readonly current?: DocumentDeclaration;
}
export function documentPreview(result: Output, saved: Saved): DocumentPreview {
  if (!("preview" in result) || !isDeepStrictEqual(result.preview.binding, saved.binding))
    throw new IncompatibleNative("Changed Document preview");
  const { position: cut, reason, current } = result.preview;
  return Object.freeze({
    position: position(cut),
    reason,
    ...(current === null ? {} : { current: declaration(current) }),
  });
}
