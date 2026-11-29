import { Busy, Closed, IncompatibleNative } from "@transit/client";
import { integer } from "@transit/client/internal";
import { digest, nativeWide, positive } from "./catalog.ts";
import { decode } from "./document-changes.ts";
import { validation } from "./validation.ts";
import type { ReplayAction, ReplayResult } from "./wire.ts";

type Open = Extract<ReplayAction, { open: unknown }>["open"];
type Call = (action: ReplayAction) => Promise<ReplayResult>;
type Kind = Extract<ReplayResult, { member: unknown }>["member"]["kind"];
type WireCoverage = Extract<ReplayResult, { opened: unknown }>["opened"]["coverage"];
export type Policy = Open["policy"];

export class Reference {
  readonly #saved: string;
  readonly chain: string;
  private constructor(saved: string, chain: string) {
    this.#saved = saved;
    this.chain = digest(chain);
    Object.freeze(this);
  }
  static restore(saved: string): Reference {
    if (typeof saved !== "string" || Buffer.byteLength(saved) > 16 * 1024)
      throw new TypeError("Invalid saved Exchange reference");
    const value = JSON.parse(saved) as unknown;
    if (
      typeof value !== "object" ||
      value === null ||
      !("capture" in value) ||
      !("chain" in value) ||
      Object.keys(value).length !== 2 ||
      typeof value.chain !== "string" ||
      !validation.ReplayAction!({ open: { ...value, policy: "captured" } })
    )
      throw new IncompatibleNative("Invalid Exchange reference or definition");
    return new Reference(JSON.stringify(value), value.chain);
  }
  save(): string {
    return this.#saved;
  }
}

export interface Coverage {
  readonly members: number;
  readonly bytes: bigint;
  readonly chain: string;
}
export function coverage(value: WireCoverage): Coverage {
  return Object.freeze({
    members: integer(value.members, "members", 0, 0xffffffff),
    bytes: nativeWide(value.bytes),
    chain: digest(value.chain),
  });
}
export interface Member {
  readonly kind: "member";
  readonly ordinal: number;
  readonly part: Readonly<Kind>;
  readonly data: Uint8Array;
}
export interface Completion {
  readonly kind: "complete";
  readonly protocol: "http" | "grpc";
  readonly status: number;
  readonly coverage: Coverage;
}

export class Reader implements AsyncDisposable {
  readonly #call: Call;
  readonly #scope: string;
  readonly coverage: Coverage;
  #next = 0;
  #size = 0n;
  #protocol?: "http" | "grpc";
  #complete?: Completion;
  #busy = false;
  #failed = false;
  #closed = false;
  private constructor(call: Call, scope: string, basis: Coverage) {
    this.#call = call;
    this.#scope = scope;
    this.coverage = basis;
  }
  static async open(call: Call, ref: Reference, policy: Policy): Promise<Reader> {
    if (!(ref instanceof Reference) || !["captured", "require_unredacted"].includes(policy))
      throw new TypeError("Expected an Exchange reference and replay policy");
    const value = await call({ open: { ...JSON.parse(ref.save()), policy } });
    if (!("opened" in value)) throw new IncompatibleNative("Expected an open Exchange cursor");
    const scope = positive(nativeWide(value.opened.scope)).toString();
    try {
      const basis = coverage(value.opened.coverage);
      if (basis.chain !== ref.chain) throw new IncompatibleNative("Exchange chain changed");
      return new Reader(call, scope, basis);
    } catch (error) {
      await call({ close: scope });
      throw error;
    }
  }
  get completion(): Completion | undefined {
    return this.#complete;
  }
  async read(): Promise<Member | Completion> {
    if (this.#closed || this.#complete || this.#failed) throw new Closed("Exchange cursor ended");
    if (this.#busy) throw new Busy("Exchange cursor operation in progress");
    this.#busy = true;
    try {
      const result = await this.#call({ next: this.#scope });
      if ("member" in result) {
        const { ordinal, bytes, kind } = result.member;
        const protocol = "http" in kind ? "http" : "grpc";
        const data = decode(bytes);
        const size = this.#size + BigInt(data.length);
        if (
          ordinal !== this.#next ||
          ordinal >= this.coverage.members ||
          data.length > 16384 ||
          size > this.coverage.bytes ||
          (this.#protocol && this.#protocol !== protocol)
        )
          throw new IncompatibleNative("Exchange member differs from the opened transcript");
        this.#size = size;
        this.#next++;
        this.#protocol = protocol;
        return { kind: "member", ordinal, part: Object.freeze(kind), data };
      }
      if (!("complete" in result)) throw new IncompatibleNative("Missing Exchange terminal");
      const basis = coverage(result.complete.coverage);
      const terminal = result.complete.terminal;
      const protocol = "http" in terminal ? "http" : "grpc";
      const status =
        "http" in terminal
          ? integer(terminal.http.status, "HTTP status", 200, 599)
          : integer(terminal.grpc.status, "gRPC status", 0, 16);
      if (
        basis.members !== this.#next ||
        basis.members !== this.coverage.members ||
        basis.bytes !== this.#size ||
        basis.bytes !== this.coverage.bytes ||
        basis.chain !== this.coverage.chain ||
        (this.#protocol && this.#protocol !== protocol)
      )
        throw new IncompatibleNative("Incomplete Exchange terminal coverage");
      this.#complete = Object.freeze({ kind: "complete", coverage: basis, status, protocol });
      return this.#complete;
    } catch (error) {
      this.#failed = true;
      throw error;
    } finally {
      this.#busy = false;
    }
  }
  async close(): Promise<void> {
    if (this.#closed) return;
    if (this.#busy) throw new Busy("Exchange cursor operation in progress");
    this.#busy = true;
    try {
      if (!("closed" in (await this.#call({ close: this.#scope }))))
        throw new IncompatibleNative("Missing Exchange cursor closure");
      this.#closed = true;
    } finally {
      this.#busy = false;
    }
  }
  async [Symbol.asyncDispose](): Promise<void> {
    await this.close();
  }
}
