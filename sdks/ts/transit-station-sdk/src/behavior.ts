import { IncompatibleNative, TurnExpired, UnknownOutcome } from "@transit/client";
import { integer } from "@transit/client/internal";
import { isDeepStrictEqual } from "node:util";
import { Buffer } from "node:buffer";
import contract from "./contract.json" with { type: "json" };
import {
  interpretation,
  scope,
  positive,
  name,
  digest,
  type Interpretation,
  Connection,
  fromScope,
  position,
} from "./catalog.ts";
import { expected } from "./catalog-document.ts";
import { nativeWide, wide } from "./values.ts";
import {
  encodeField,
  decodeField,
  encodeAtom,
  encodeType,
  encodeCell,
  decodeCell,
  type Field,
  type Descriptor,
  type Cell,
  type Atom,
} from "./logical-values.ts";
import { validation } from "./validation.ts";
import type { BehaviorAction, BehaviorResult } from "./wire.ts";

type Bind = Extract<BehaviorAction, { bind: unknown }>["bind"];
type Actor = Bind["actor"];
type Ready = Extract<BehaviorResult, { ready: unknown }>["ready"];
type Action = Extract<BehaviorAction, { apply: unknown }>["apply"]["work"];
type Invoke = (action: BehaviorAction) => Promise<BehaviorResult>;
export type Result = Extract<BehaviorResult, { result: unknown }>["result"];
export type Failure = "block_input" | "stop";
const definition = contract.definition as Actor["definition"];

export interface Partition {
  readonly interpretation: Interpretation;
  readonly index: number;
}
function partition(value: Partition): Actor["inbox"] {
  return {
    definition,
    interpretation: expected(value.interpretation),
    partition: integer(value.index, "partition", 0, 0xffffffff),
  };
}
function fromPartition(p: Actor["inbox"]): Partition {
  if (p.definition !== definition) throw new IncompatibleNative("Foreign Station partition");
  return Object.freeze({ interpretation: interpretation(p.interpretation), index: p.partition });
}
export interface Declaration {
  readonly connection: Connection;
  readonly principal: number;
  readonly namespace: bigint;
  readonly pid: bigint;
  readonly code: number;
  readonly workload?: string;
  readonly behavior: string;
  readonly control: Interpretation;
  readonly state: Interpretation;
  readonly table: Interpretation;
  readonly tableName: string;
  readonly document?: Partition;
  readonly inbox: Partition;
  readonly journal: Partition;
  readonly outbox: Partition;
  readonly leaseMs: bigint;
  readonly limits: {
    readonly bytes: bigint;
    readonly reads: number;
    readonly writes: number;
    readonly outputs: number;
  };
  readonly transaction: {
    readonly residentBytes: bigint;
    readonly workspaceBytes: bigint;
    readonly participants: bigint;
    readonly statements: bigint;
    readonly savepoints: number;
  };
  readonly protocol: "raw_cast" | "envelope";
  readonly mailboxes: readonly Partition[];
  readonly timers?: Partition;
  readonly maxConflictRetries: number;
}
function requireBind(raw: unknown): Bind {
  if (!validation.BehaviorAction!({ bind: raw })) throw new TypeError("Invalid Station binding");
  const b = raw as Bind;
  const a = b.actor,
    x = b.activation;
  if (
    a.definition !== definition ||
    x.input !== null ||
    x.realm !== String(a.connection.scope.realm) ||
    x.pid !== a.pid ||
    x.code !== a.code ||
    x.workload !== a.workload ||
    nativeWide(x.generation) === 0n
  )
    throw new TypeError("Foreign Station activation");
  return b;
}
/** Serializable declaration and execution identity. A live callback scope is handle-local. */
export class Binding {
  readonly #saved: string;
  readonly connection: Connection;
  readonly principal: bigint;
  readonly tableName: string;
  private constructor(raw: Bind) {
    const b = requireBind(raw);
    const conn = b.actor.connection;
    this.connection = new Connection(
      fromScope(conn.scope),
      conn.audience,
      nativeWide(conn.branch),
      conn.role ?? undefined,
    );
    this.principal = nativeWide(b.activation.principal);
    this.tableName = b.actor.table_name;
    this.#saved = JSON.stringify(b);
    Object.freeze(this);
  }
  static declare(a: Declaration, principal: bigint, generation: bigint): Binding {
    const tx = a.transaction;
    if (a.mailboxes.length > 4) throw new RangeError("Too many Station mailboxes");
    const actor: Actor = {
      definition,
      connection: {
        scope: scope(a.connection.scope),
        audience: a.connection.audience,
        branch: a.connection.branch.toString(),
        principal: integer(a.principal, "principal", 0),
        role: a.connection.role ?? null,
      },
      namespace: positive(a.namespace).toString(),
      pid: positive(a.pid).toString(),
      code: integer(a.code, "code"),
      workload: a.workload === undefined ? null : digest(a.workload),
      behavior: digest(a.behavior),
      control: expected(a.control),
      state: expected(a.state),
      table: expected(a.table),
      document: a.document === undefined ? null : partition(a.document),
      table_name: name(a.tableName),
      inbox: partition(a.inbox),
      journal: partition(a.journal),
      outbox: partition(a.outbox),
      lease_ms: positive(a.leaseMs).toString(),
      limits: {
        bytes: positive(a.limits.bytes).toString(),
        reads: integer(a.limits.reads, "reads", 1, 16),
        writes: integer(a.limits.writes, "writes", 1, 16),
        outputs: integer(a.limits.outputs, "outputs", 0, 4),
      },
      transaction: {
        resident_bytes: positive(tx.residentBytes).toString(),
        workspace_bytes: positive(tx.workspaceBytes).toString(),
        participants: positive(tx.participants).toString(),
        statements: positive(tx.statements).toString(),
        savepoints: integer(tx.savepoints, "savepoints", 0),
      },
      protocol: a.protocol,
      mailboxes: a.mailboxes.map(partition),
      timers: a.timers === undefined ? null : partition(a.timers),
      max_conflict_retries: integer(a.maxConflictRetries, "conflict retries", 0, 255),
    };
    return new Binding({
      actor,
      activation: {
        realm: String(actor.connection.scope.realm),
        pid: actor.pid,
        principal: wide(principal).toString(),
        generation: positive(generation).toString(),
        code: actor.code,
        workload: actor.workload,
        input: null,
      },
    });
  }
  save(): string {
    return this.#saved;
  }
  static restore(text: string): Binding {
    if (typeof text !== "string" || Buffer.byteLength(text) > 65536)
      throw new RangeError("Station binding exceeds its bound");
    return new Binding(requireBind(JSON.parse(text)));
  }
}

function bytes(value: Uint8Array): { base64: string } {
  if (!(value instanceof Uint8Array) || value.byteLength > 65536)
    throw new RangeError("Station value exceeds its bound");
  return { base64: Buffer.from(value).toString("base64") };
}
function decode(value: { base64: string }): Uint8Array {
  if (value.base64.length > 87384) throw new IncompatibleNative("Oversize Station value");
  const result = Buffer.from(value.base64, "base64");
  if (result.length > 65536 || result.toString("base64") !== value.base64)
    throw new IncompatibleNative("Invalid Station binary");
  return new Uint8Array(result);
}
function done(result: BehaviorResult): void {
  if (!("done" in result)) throw new IncompatibleNative("Unexpected Station completion");
}
function settled(result: BehaviorResult): Result {
  if (!("result" in result)) throw new IncompatibleNative("Unexpected Station settlement");
  return result.result;
}
function operation(value: Ready["source"]["operation"]) {
  return Object.freeze({
    realm: value.scope.realm,
    resource: value.scope.resource,
    catalog: nativeWide(value.scope.catalog),
    principal: value.principal,
    operation: nativeWide(value.operation),
  });
}
function origin(value: Ready["origin"]) {
  if (value === null) return undefined;
  if ("actor" in value) {
    const a = value.actor;
    return Object.freeze({
      kind: "actor" as const,
      realm: nativeWide(a.realm),
      principal: nativeWide(a.principal),
      generation: nativeWide(a.generation),
      pid: nativeWide(a.pid),
      code: a.code,
      workload: a.workload ?? undefined,
      transaction: operation(a.transaction),
    });
  }
  return "observer" in value
    ? Object.freeze({ kind: "observer" as const, principal: nativeWide(value.observer) })
    : Object.freeze({ kind: "external" as const, principal: nativeWide(value.external) });
}
export class Uncertain extends UnknownOutcome {
  readonly binding: Binding;
  readonly claimTurn: bigint | undefined;
  constructor(binding: Binding, claimTurn: bigint | undefined, cause: UnknownOutcome) {
    super("Station operation outcome is uncertain", {
      phase: cause.phase,
      ...(cause.code === undefined ? {} : { code: cause.code }),
      ...(cause.status === undefined ? {} : { status: cause.status }),
      ...(cause.diagnostic === undefined ? {} : { diagnostic: cause.diagnostic }),
      diagnosticInvalid: cause.diagnosticInvalid,
    });
    this.binding = binding;
    this.claimTurn = claimTurn;
  }
}
export class BehaviorSession {
  readonly #call: Invoke;
  readonly #bound: Bind;
  private constructor(call: Invoke, binding: Bind) {
    this.#call = call;
    this.#bound = binding;
  }
  static async bind(call: Invoke, binding: Binding): Promise<BehaviorSession> {
    const b = requireBind(JSON.parse(binding.save()));
    const invoke: Invoke = async (action) => {
      try {
        return await call(action);
      } catch (error) {
        if (error instanceof UnknownOutcome)
          throw new Uncertain(
            binding,
            "release_input" in action ? nativeWide(action.release_input) : undefined,
            error,
          );
        throw error;
      }
    };
    done(await invoke({ bind: b }));
    return new BehaviorSession(invoke, b);
  }
  async bootstrap(): Promise<void> {
    done(await this.#call({ bootstrap: {} }));
  }
  async retryBlocked(): Promise<void> {
    done(await this.#call({ retry_blocked: {} }));
  }
  async releaseInput(claimTurn: bigint) {
    const result = await this.#call({ release_input: positive(claimTurn).toString() });
    if ("released" in result) {
      const r = result.released;
      if (
        isDeepStrictEqual(r.release.claim.claim.target, this.#bound.actor.inbox) &&
        BigInt(r.release.operation.principal) === nativeWide(this.#bound.activation.principal) &&
        isDeepStrictEqual(r.release.operation.scope, this.#bound.actor.connection.scope) &&
        r.accepted.partition === r.release.claim.accepted.partition &&
        nativeWide(r.accepted.next_lsn) > nativeWide(r.release.claim.accepted.next_lsn)
      )
        return position(r.accepted);
    }
    throw new Uncertain(
      Binding.restore(JSON.stringify(this.#bound)),
      claimTurn,
      new UnknownOutcome("Invalid Station release receipt", { phase: "behavior_release_input" }),
    );
  }
  async inspect() {
    const result = await this.#call({ inspect: {} });
    if (!("state" in result)) throw new IncompatibleNative("Expected Station head");
    const s = result.state;
    return Object.freeze({
      declaration: digest(s.declaration),
      initialized: s.initialized,
      nextTurn: nativeWide(s.next_turn),
      completed: nativeWide(s.completed),
      blocked: s.blocked,
      retired: s.retired,
      pending: s.pending === null ? undefined : operation(s.pending),
    });
  }
  async open(failure: Failure = "block_input"): Promise<Turn | Result> {
    const result = await this.#call({ open: failure });
    if ("result" in result) return result.result;
    if (
      !("ready" in result) ||
      !isDeepStrictEqual(result.ready.source.target, this.#bound.actor.inbox) ||
      result.ready.scope.generation !== this.#bound.activation.generation ||
      nativeWide(result.ready.claim_turn) === 0n ||
      nativeWide(result.ready.claim_turn) > nativeWide(result.ready.scope.turn) ||
      result.ready.scope.principal !== this.#bound.activation.principal
    )
      throw new IncompatibleNative("Foreign Station input or callback scope");
    return new Turn(this.#call, result.ready, this.#bound.actor.document);
  }
  async step(
    handler: (turn: Turn) => void | Promise<void>,
    failure: Failure = "block_input",
  ): Promise<Result> {
    const turn = await this.open(failure);
    if (typeof turn === "string") return turn;
    try {
      await handler(turn);
    } catch (error) {
      await turn.fail();
      throw error;
    }
    return turn.finish();
  }
}

type WireDocumentHead = NonNullable<
  Extract<BehaviorResult, { document_head: unknown }>["document_head"]
>;
type WireDocumentCut = Extract<Action, { document_delete: unknown }>["document_delete"];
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
function documentId(value: Uint8Array): string {
  if (!(value instanceof Uint8Array) || value.length !== 16 || !value.some((byte) => byte !== 0))
    throw new TypeError("Invalid Document identity");
  return Buffer.from(value).toString("hex");
}
function lineage(value: DocumentLineage): WireLineage {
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

const liveCuts = new WeakMap<DocumentHead, string>();
export class DocumentHead {
  readonly document: string;
  readonly partition: Partition;
  readonly mergeEpoch: bigint;
  readonly retainedFrom: bigint;
  readonly revision: bigint;
  readonly state;
  readonly accepted;
  readonly conflicts?: number;
  readonly deletedRevision?: bigint;
  readonly deletion?: ReturnType<typeof position>;

  constructor(raw: WireDocumentHead, declared: Actor["inbox"], document: string) {
    const live = "live" in raw;
    const cut = live ? raw.live.cut : raw.deleted.previous;
    this.document = cut.target.document;
    this.partition = fromPartition(cut.target.partition);
    const selected = fromPartition(declared);
    if (
      document !== this.document ||
      selected.index !== this.partition.index ||
      !isDeepStrictEqual(selected.interpretation.object, this.partition.interpretation.object) ||
      selected.interpretation.revision < this.partition.interpretation.revision ||
      (selected.interpretation.revision === this.partition.interpretation.revision &&
        selected.interpretation.digest !== this.partition.interpretation.digest)
    )
      throw new IncompatibleNative("Foreign Document head");
    this.mergeEpoch = positive(nativeWide(cut.merge_epoch));
    this.revision = positive(nativeWide(cut.accepted_revision));
    this.retainedFrom = positive(nativeWide(cut.retained_from));
    this.accepted = position(cut.accepted);
    this.state = Object.freeze({
      bytes: positive(nativeWide(cut.state.bytes)),
      digest: digest(cut.state.sha256),
    });
    if (
      this.retainedFrom > this.revision ||
      this.accepted.nextLsn === 0n ||
      this.accepted.partition === 0n
    )
      throw new IncompatibleNative("Invalid Document revision");
    if (live) {
      this.conflicts = integer(raw.live.unresolved_conflicts, "conflicts", 0, 65535);
      liveCuts.set(this, JSON.stringify(cut));
    } else {
      this.deletedRevision = nativeWide(raw.deleted.deleted_revision);
      this.deletion = position(raw.deleted.accepted);
      if (
        this.deletedRevision !== this.revision + 1n ||
        this.deletion.partition !== this.accepted.partition ||
        this.deletion.nextLsn <= this.accepted.nextLsn
      )
        throw new IncompatibleNative("Invalid Document tombstone");
    }
    Object.freeze(this);
  }
}

export class Turn {
  readonly #call: Invoke;
  readonly #scope: Ready["scope"];
  #closed = false;
  readonly input;
  readonly turn: bigint;
  readonly #document: Actor["document"];
  constructor(call: Invoke, event: Ready, document: Actor["document"]) {
    this.#document = document;
    this.#call = call;
    this.#scope = event.scope;
    this.turn = nativeWide(event.scope.turn);
    this.input = Object.freeze({
      queue: fromPartition(event.source.target),
      claimTurn: nativeWide(event.claim_turn),
      operation: operation(event.source.operation),
      ordinal: event.source.ordinal,
      kind: event.kind,
      correlation: nativeWide(event.correlation),
      body: decode(event.input),
      origin: origin(event.origin),
    });
  }
  #check(): void {
    if (this.#closed) throw new TurnExpired("Station callback scope closed");
  }
  #work(work: Action): Promise<BehaviorResult> {
    this.#check();
    return this.#call({ apply: { scope: this.#scope, work } });
  }
  async get(key: Uint8Array): Promise<Uint8Array | undefined> {
    const result = await this.#work({ get: bytes(key) });
    if (!("value" in result)) throw new IncompatibleNative("Expected Station KV value");
    return result.value === null ? undefined : decode(result.value);
  }
  async put(key: Uint8Array, value: Uint8Array): Promise<void> {
    done(await this.#work({ put: { key: bytes(key), value: bytes(value) } }));
  }
  async delete(key: Uint8Array): Promise<void> {
    done(await this.#work({ delete: bytes(key) }));
  }
  async journal(value: Uint8Array): Promise<void> {
    done(await this.#work({ journal: bytes(value) }));
  }
  async emit(value: Uint8Array): Promise<void> {
    done(await this.#work({ emit: bytes(value) }));
  }
  async documentHead(document: Uint8Array): Promise<DocumentHead | undefined> {
    const identity = documentId(document);
    const result = await this.#work({ document_head: identity });
    if (!("document_head" in result) || this.#document === null)
      throw new IncompatibleNative("Unexpected Document head");
    return result.document_head === null
      ? undefined
      : new DocumentHead(result.document_head, this.#document, identity);
  }
  async changeDocument(
    document: Uint8Array,
    mergeEpoch: bigint,
    baseRevision: bigint,
    change: DocumentChange,
    byteLimit = 65536,
  ): Promise<void> {
    done(
      await this.#work({
        document_change: {
          definition,
          document: documentId(document),
          merge_epoch: positive(mergeEpoch).toString(),
          base_revision: wide(baseRevision).toString(),
          change: encodeChange(change),
          byte_limit: integer(byteLimit, "encoded change bytes", 1, 65536),
        },
      }),
    );
  }
  async writeDocument(
    document: Uint8Array,
    basis: DocumentLineage,
    operations: number,
    payload: Uint8Array,
  ): Promise<void> {
    done(
      await this.#work({
        document_mutation: {
          definition,
          document: documentId(document),
          lineage: lineage(basis),
          operations: integer(operations, "operations", 1, 65535),
          payload: bytes(payload),
        },
      }),
    );
  }
  async deleteDocument(expected: DocumentHead): Promise<void> {
    const cut = liveCuts.get(expected);
    if (cut === undefined) throw new TypeError("Expected a live Document head");
    done(await this.#work({ document_delete: JSON.parse(cut) as WireDocumentCut }));
  }
  async readTable(
    key: readonly { field: Field; cell: Cell }[],
  ): Promise<readonly { field: Field; cell: Cell }[] | undefined> {
    if (key.length > 128) throw new RangeError("Too many key columns");
    const result = await this.#work({
      read_table: key.map((v) => ({ field: encodeField(v.field), cell: encodeCell(v.cell) })),
    });
    if (!("row" in result)) throw new IncompatibleNative("Expected Station Table row");
    return result.row === null
      ? undefined
      : result.row.map((v) => ({ field: decodeField(v.field), cell: decodeCell(v.cell) }));
  }
  async table(
    sql: string,
    parameters: readonly ({ type: Descriptor; atom: Atom } | null)[] = [],
  ): Promise<void> {
    if (parameters.length > 128) throw new RangeError("Too many Table parameters");
    done(
      await this.#work({
        table: {
          sql,
          parameters: parameters.map((v) =>
            v === null ? null : { type: encodeType(v.type), atom: encodeAtom(v.atom) },
          ),
        },
      }),
    );
  }
  async cast(inbox: Partition, pid: bigint, payload: Uint8Array): Promise<void> {
    done(
      await this.#work({
        cast: { inbox: partition(inbox), pid: positive(pid).toString(), payload: bytes(payload) },
      }),
    );
  }
  async call(
    inbox: Partition,
    pid: bigint,
    payload: Uint8Array,
    deadlineMs?: bigint,
    observer?: bigint,
  ): Promise<bigint> {
    const result = await this.#work({
      call: {
        message: {
          inbox: partition(inbox),
          pid: positive(pid).toString(),
          payload: bytes(payload),
        },
        deadline_ms: deadlineMs === undefined ? null : positive(deadlineMs).toString(),
        observer: observer === undefined ? null : positive(observer).toString(),
      },
    });
    if (!("correlation" in result))
      throw new IncompatibleNative("Expected Station call correlation");
    return nativeWide(result.correlation);
  }
  async reply(inbox: Partition, payload: Uint8Array): Promise<void> {
    done(await this.#work({ reply: { inbox: partition(inbox), payload: bytes(payload) } }));
  }
  async cancelWait(correlation: bigint): Promise<void> {
    done(await this.#work({ cancel_wait: positive(correlation).toString() }));
  }
  async waiting(correlation: bigint) {
    const r = await this.#work({ waiting: positive(correlation).toString() });
    if (!("waiting" in r)) throw new IncompatibleNative("Expected Station wait record");
    const w = r.waiting;
    if (w === null) return undefined;
    if (w.definition !== definition || w.version !== 1)
      throw new IncompatibleNative("Foreign Station wait record");
    return Object.freeze({
      phase: w.phase,
      targetPid: nativeWide(w.target_pid),
      targetInbox: fromPartition(w.target_inbox),
      deadlineMs: w.deadline_ms == null ? undefined : nativeWide(w.deadline_ms),
      observer: w.observer == null ? undefined : nativeWide(w.observer),
      createdTurn: nativeWide(w.created_turn),
      resolutionTurn: nativeWide(w.resolution_turn),
    });
  }
  async finish(): Promise<Result> {
    this.#check();
    this.#closed = true;
    return settled(await this.#call({ finish: this.#scope }));
  }
  async fail(): Promise<Result> {
    this.#check();
    this.#closed = true;
    return settled(await this.#call({ fail: this.#scope }));
  }
}
