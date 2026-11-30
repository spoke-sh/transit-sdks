/** Signed requester for retained direct query results. */
import { isDeepStrictEqual } from "node:util";
import { Credential, IncompatibleNative, UnknownOutcome } from "@transit/client";
import type { ClientConfig } from "@transit/client";
import { configuration, text } from "@transit/client/internal";
import { QueryBridge } from "./bridge.ts";
import {
  Connection,
  definition,
  digest,
  nativeWide,
  parseSaved,
  positive,
  position,
  type Position,
} from "./catalog.ts";
import { encodeAtom, type Atom } from "./logical-values.ts";
import { wide } from "./values.ts";
import { validation } from "./validation.ts";
import type { UnifiedQueryAction, UnifiedQueryResult } from "./wire.ts";

type Action = Extract<UnifiedQueryAction, { retained: unknown }>["retained"];
type Result = Extract<UnifiedQueryResult, { retained: unknown }>["retained"];
type Read = Extract<Action, { read: unknown }>["read"];
const zero = "0".repeat(64);

export class Reference {
  readonly slot: string;
  readonly database: bigint;
  readonly schema: bigint;
  readonly objectId: bigint;
  readonly kind: Read["kind"];

  constructor(
    slot: string,
    database: bigint,
    schema: bigint,
    objectId: bigint,
    kind: Read["kind"],
  ) {
    this.slot = slot;
    this.database = database;
    this.schema = schema;
    this.objectId = objectId;
    this.kind = kind;

    const value = this.read(new Cursor());
    if (!validation.UnifiedQueryAction?.({ retained: { read: value } }))
      throw new TypeError("Invalid retained result reference");
    definition(value.slot.definition);
    if (new Set([database, schema, objectId]).size !== 3)
      throw new TypeError("Expected distinct policy objects");
    Object.freeze(this);
  }
  /** @internal */
  read(cursor: Cursor): Read {
    return {
      slot: parseSaved(this.slot) as Read["slot"],
      kind: this.kind,
      cursor: cursor.wire(),
      authority: {
        database: positive(this.database).toString(),
        schema: positive(this.schema).toString(),
        table: positive(this.objectId).toString(),
      },
    };
  }
}

export class Cursor {
  readonly index: bigint;
  readonly rows: bigint;
  readonly previous: string;
  readonly done: boolean;
  readonly basis: string | undefined;
  readonly schema: string | undefined;

  constructor(
    index = 0n,
    rows = 0n,
    previous = zero,
    done = false,
    basis?: string,
    schema?: string,
  ) {
    this.index = index;
    this.rows = rows;
    this.previous = previous;
    this.done = done;
    this.basis = basis;
    this.schema = schema;

    wide(index);
    wide(rows);
    digest(previous);
    if (typeof done !== "boolean") throw new TypeError("Expected a boolean terminal flag");
    if (index === 0n) {
      if (rows || done || previous !== zero || basis !== undefined || schema !== undefined)
        throw new TypeError("Invalid initial cursor");
    } else {
      if (basis === undefined || schema === undefined)
        throw new TypeError("Missing retained query basis or schema");
      digest(basis);
      digest(schema);
    }
    Object.freeze(this);
  }
  /** @internal */
  wire(): Read["cursor"] {
    return {
      index: this.index.toString(),
      rows: this.rows.toString(),
      previous: this.previous,
      done: this.done,
      source:
        this.basis === undefined || this.schema === undefined
          ? null
          : { basis: this.basis, schema: this.schema },
    };
  }
}

export class Prepared {
  readonly data: string;
  readonly cancelling: boolean;

  private constructor(data: string, cancelling: boolean) {
    this.data = data;
    this.cancelling = cancelling;

    Object.freeze(this);
  }
  static restore(data: string): Prepared {
    const signed = JSON.parse(text(data, 16384)) as { action?: unknown };
    const action = signed?.action;
    if (action === null || typeof action !== "object" || Object.keys(action).length !== 1)
      throw new TypeError("Invalid saved retained result operation");
    const [kind] = Object.keys(action);
    if (kind === "cancel") return new Prepared(data, true);
    if (kind === "status" || kind === "read") return new Prepared(data, false);
    throw new TypeError("Invalid saved retained result operation");
  }
}
export interface Page {
  readonly commitments: readonly string[];
  readonly arrow: Uint8Array;
  readonly rows: number;
  readonly total: bigint | null;
  readonly cursor: Cursor;
}
export interface SelectOperations {
  readonly job: bigint;
  readonly pin: bigint;
  readonly release: bigint | null;
  readonly append: bigint;
}
export class SelectPublication {
  readonly saved: string;
  readonly reference: Reference;
  constructor(saved: string, reference: Reference) {
    this.saved = text(saved, 65536);
    this.reference = reference;
    if (!(reference instanceof Reference))
      throw new TypeError("Expected a retained result reference");
    Object.freeze(this);
  }
}
export interface Enqueued {
  readonly operation: bigint;
  readonly first: bigint;
  readonly next: bigint;
  readonly accepted: Position;
}
export class Uncertain<
  Work extends Prepared | SelectPublication = Prepared,
> extends UnknownOutcome {
  readonly original: Work;

  constructor(original: Work, cause: UnknownOutcome | IncompatibleNative) {
    super(
      original instanceof Prepared
        ? "Retained cancellation outcome is uncertain"
        : "Query publication outcome is uncertain",
      {
        phase: cause.phase,
        ...(cause.status === undefined ? {} : { status: cause.status }),
        ...(cause.code === undefined ? {} : { code: cause.code }),
        ...(cause.diagnostic === undefined ? {} : { diagnostic: cause.diagnostic }),
        diagnosticInvalid: cause.diagnosticInvalid,
      },
    );
    this.original = original;
  }
}

export class Client {
  readonly #bridge: QueryBridge;
  private constructor(bridge: QueryBridge) {
    this.#bridge = bridge;
  }
  static async open(
    config: ClientConfig,
    credential: Credential,
    connection: Connection,
    resultUrl: string,
  ): Promise<Client> {
    const native = configuration(config);
    if (
      !(credential instanceof Credential) ||
      !(connection instanceof Connection) ||
      connection.scope.resource.realm !== credential.realm
    )
      throw new TypeError(
        "Expected the requester credential and catalog connection in the same realm",
      );
    const retained = {
      url: configuration({ ...config, url: resultUrl }).url,
      connection: {
        scope: {
          realm: credential.realm,
          resource: connection.scope.resource.resource,
          catalog: connection.scope.catalog.toString(),
        },
        branch: connection.branch.toString(),
        principal: credential.principal,
        audience: connection.audience,
        role: connection.role ?? null,
      },
    };
    return new Client(
      await QueryBridge.open(
        native.url,
        credential.seedFile,
        { retained, timeout_ms: native.timeoutMs },
        native.nativeHost,
      ),
    );
  }
  private async call(action: Action, mutation = false): Promise<Result> {
    const result = await this.#bridge.call({ retained: action }, mutation);
    if (!("retained" in result)) throw new IncompatibleNative("Expected a retained result");
    return result.retained;
  }
  private async prepare(action: Action): Promise<Prepared> {
    const result = await this.call(action);
    if (!("prepared" in result)) throw new IncompatibleNative("Missing signed result operation");
    return Prepared.restore(result.prepared);
  }
  prepareRead(reference: Reference, cursor = new Cursor()): Promise<Prepared> {
    return this.prepare({ read: reference.read(cursor) });
  }
  prepareReadPair(first: Reference, second: Reference, cursor = new Cursor()): Promise<Prepared> {
    const a = first.read(cursor);
    const b = second.read(cursor);
    if (!isDeepStrictEqual(a.slot, b.slot))
      throw new TypeError("Retained sources refer to different query jobs");
    return this.prepare({
      read_pair: {
        slot: a.slot,
        cursor: a.cursor,
        sources: [
          { authority: a.authority, kind: a.kind },
          { authority: b.authority, kind: b.kind },
        ],
      },
    });
  }
  prepareStatus(first: Reference, second?: Reference): Promise<Prepared> {
    const current = first.read(new Cursor());
    const sources = [{ kind: current.kind, authority: current.authority }];
    if (second) {
      const next = second.read(new Cursor());
      if (!isDeepStrictEqual(current.slot, next.slot))
        throw new TypeError("Retained sources refer to different query jobs");
      sources.push({ kind: next.kind, authority: next.authority });
    }
    return this.prepare({ status: { slot: current.slot, sources } });
  }
  async prepareSelect(
    queue: string,
    source: string,
    sql: string,
    parameters: readonly (Atom | null)[],
    operations: SelectOperations,
  ): Promise<SelectPublication> {
    type Input = Extract<Action, { prepare_select: unknown }>["prepare_select"];
    const { job, pin, release, append } = operations;
    const ids = release === null ? [job, pin, append] : [job, pin, release, append];
    if (new Set(ids).size !== ids.length)
      throw new TypeError("Expected distinct original operations");
    const action: Action = {
      prepare_select: {
        queue: parseSaved(queue) as Input["queue"],
        source: parseSaved(source) as Input["source"],
        sql: text(sql, 65536),
        parameters: parameters.map((value) => (value === null ? null : encodeAtom(value))),
        operations: {
          job: positive(job).toString(),
          pin: positive(pin).toString(),
          release: release === null ? null : positive(release).toString(),
          append: positive(append).toString(),
        },
      },
    };
    if (!validation.UnifiedQueryAction?.({ retained: action }))
      throw new TypeError("Invalid registered SELECT");
    const result = await this.call(action);
    if (!("selection" in result)) throw new IncompatibleNative("Missing signed SELECT publication");
    const { saved, slot, authority, kind } = result.selection;
    return new SelectPublication(
      saved,
      new Reference(
        JSON.stringify(slot),
        nativeWide(authority.database),
        nativeWide(authority.schema),
        nativeWide(authority.table),
        kind,
      ),
    );
  }
  async publishSelect(work: SelectPublication): Promise<Enqueued> {
    if (!(work instanceof SelectPublication))
      throw new TypeError("Expected a saved SELECT publication");
    try {
      const result = await this.call({ publish_select: work.saved }, true);
      if (!("enqueued" in result)) throw new IncompatibleNative("Missing Query Queue receipt");
      const receipt = result.enqueued;
      const first = nativeWide(receipt.first),
        next = nativeWide(receipt.next);
      const accepted = position(receipt.accepted);
      if (
        receipt.append.kind !== "queue" ||
        receipt.append.rows !== "1" ||
        receipt.append.producer !== null ||
        receipt.append.capture !== null ||
        next !== first + 1n ||
        accepted.nextLsn === 0n
      )
        throw new IncompatibleNative("Invalid registered Query Queue receipt");
      return { operation: nativeWide(receipt.append.operation.operation), first, next, accepted };
    } catch (error) {
      if (error instanceof UnknownOutcome || error instanceof IncompatibleNative)
        throw new Uncertain(work, error);
      throw error;
    }
  }
  prepareCancel(reference: Reference): Promise<Prepared> {
    const { slot, authority } = reference.read(new Cursor());
    return this.prepare({ cancel: { slot, database: authority.database } });
  }
  async send(work: Prepared): Promise<Page | "running" | "complete" | "cancelled" | "rejected"> {
    if (!(work instanceof Prepared)) throw new TypeError("Expected signed retained work");
    try {
      const result = await this.call({ send: work.data }, work.cancelling);
      if ("phase" in result) {
        if (work.cancelling && result.phase === "running")
          throw new IncompatibleNative("Missing terminal cancellation outcome");
        return result.phase;
      }
      if (!("page" in result)) throw new IncompatibleNative("Missing verified result page");
      const { cursor: c, rows, total, basis, schema, arrow, commitments } = result.page;
      if (
        !c.source ||
        c.source.basis !== basis ||
        c.source.schema !== schema ||
        c.done !== (total !== null) ||
        (c.done && c.rows !== total)
      )
        throw new IncompatibleNative("Invalid retained page evidence");
      const cursor = new Cursor(
        nativeWide(c.index),
        nativeWide(c.rows),
        c.previous,
        c.done,
        basis,
        schema,
      );
      const bytes = Buffer.from(text(arrow.base64, 87384), "base64");
      if (bytes.length > 65536 || bytes.toString("base64") !== arrow.base64)
        throw new IncompatibleNative("Invalid retained Arrow payload");
      return {
        commitments: Object.freeze((commitments ?? []).map(digest)),
        arrow: new Uint8Array(bytes),
        rows,
        total: total === null ? null : nativeWide(total),
        cursor,
      };
    } catch (error) {
      if (
        work.cancelling &&
        (error instanceof UnknownOutcome || error instanceof IncompatibleNative)
      )
        throw new Uncertain(work, error);
      throw error;
    }
  }
  close(): Promise<void> {
    return this.#bridge.close();
  }
}
