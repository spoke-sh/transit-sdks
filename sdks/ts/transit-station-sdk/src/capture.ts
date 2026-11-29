import { isDeepStrictEqual } from "node:util";
import { IncompatibleNative, TransitError, UnknownOutcome } from "@transit/client";
import { integer } from "@transit/client/internal";
import { digest, nativeWide } from "./catalog.ts";
import { PreparedGrpcRequest } from "./grpc.ts";
import { PreparedHttpRequest } from "./http.ts";
import { Reference, coverage } from "./replay.ts";
import { validation } from "./validation.ts";
import type { BehaviorResult, CaptureAction, CaptureResult } from "./wire.ts";

type WireDeclaration = Extract<CaptureAction, { create: unknown }>["create"];
type Prepare = Extract<CaptureAction, { prepare: unknown }>["prepare"];
type Call = (action: CaptureAction) => Promise<CaptureResult>;

export class Declaration {
  readonly #saved: string;
  readonly protocol: "http" | "grpc";
  readonly maxMembers: number;

  private constructor(value: WireDeclaration) {
    if (value.protocol !== 1 && value.protocol !== 2)
      throw new TypeError("Expected an HTTP or gRPC capture");
    this.protocol = value.protocol === 1 ? "http" : "grpc";
    this.maxMembers = integer(value.limits.segments, "segments", 1, 0xffffffff);
    this.#saved = JSON.stringify(value);
    Object.freeze(this);
  }

  static restore(saved: string): Declaration {
    if (typeof saved !== "string" || Buffer.byteLength(saved) > 16384)
      throw new RangeError("Invalid saved capture");
    const value: unknown = JSON.parse(saved);
    if (!validation.CaptureAction!({ create: value }))
      throw new IncompatibleNative("Invalid capture declaration or definition");
    return new Declaration(value as WireDeclaration);
  }

  save(): string {
    return this.#saved;
  }
  replay(chain: string): Reference {
    return Reference.restore(JSON.stringify({ capture: this.wire(), chain }));
  }
  wire(): WireDeclaration {
    return JSON.parse(this.#saved) as WireDeclaration;
  }
}

export class Request {
  readonly declaration: Declaration;
  readonly #saved: string;
  constructor(
    declaration: Declaration,
    route: string,
    trust: string | null,
    prepared: PreparedGrpcRequest | PreparedHttpRequest,
  ) {
    if (typeof route !== "string" || Buffer.byteLength(route) > 65536)
      throw new RangeError("Invalid capture route");
    this.declaration = declaration;
    const binding = JSON.parse(route);
    if (!binding?.endpoint || binding.endpoint.ca_file != null)
      throw new TypeError("Use the installed trust digest");
    const metadata = { base64: Buffer.from(prepared.metadata).toString("base64") };
    const trust_digest = trust === null ? null : digest(trust);
    let request: Prepare["request"];
    if (prepared instanceof PreparedGrpcRequest && declaration.protocol === "grpc") {
      request = {
        grpc: {
          route: binding,
          metadata,
          batch: { base64: Buffer.from(prepared.batch).toString("base64") },
        },
      };
    } else if (prepared instanceof PreparedHttpRequest && declaration.protocol === "http") {
      request = {
        http: {
          route: binding,
          metadata,
          body: { base64: Buffer.from(prepared.body).toString("base64") },
        },
      };
    } else {
      throw new TypeError("Prepared request does not match the capture protocol");
    }
    const proposal = { capture: declaration.wire(), trust_digest, request };
    if (!validation.CaptureAction!({ prepare: { ...proposal, ordinal: 0 } }))
      throw new IncompatibleNative("Invalid Exchange proposal");
    this.#saved = JSON.stringify(proposal);
    Object.freeze(this);
  }
  member(ordinal: number): Prepare {
    return {
      ...JSON.parse(this.#saved),
      ordinal: integer(ordinal, "ordinal", 0, this.declaration.maxMembers - 1),
    };
  }
}

export class Uncertain extends UnknownOutcome {
  readonly original: string;
  constructor(original: string, cause: UnknownOutcome | IncompatibleNative) {
    super("Capture mutation outcome is uncertain", {
      phase: cause.phase,
      ...(cause.code === undefined ? {} : { code: cause.code }),
      ...(cause.status === undefined ? {} : { status: cause.status }),
      ...(cause.diagnostic === undefined ? {} : { diagnostic: cause.diagnostic }),
      diagnosticInvalid: cause.diagnosticInvalid,
    });
    this.original = original;
  }
}

async function send(call: Call, action: CaptureAction): Promise<CaptureResult> {
  try {
    return await call(action);
  } catch (error) {
    if (error instanceof UnknownOutcome || error instanceof IncompatibleNative)
      throw new Uncertain(JSON.stringify(action), error);
    throw error;
  }
}

export async function control(
  call: Call,
  operation: "create" | "abandon" | "retire",
  original: Declaration,
): Promise<void> {
  const action = { [operation]: original.wire() } as CaptureAction;
  const result = await send(call, action);
  if (!("done" in result))
    throw new Uncertain(JSON.stringify(action), new IncompatibleNative("Missing capture receipt"));
}

export async function configureAttempts(call: Call, original: Declaration, limit: number) {
  const action = {
    attempts: { capture: original.wire(), limit: integer(limit, "attempt limit", 1, 0xffffffff) },
  };
  const result = await send(call, action);
  if (!("done" in result))
    throw new Uncertain(
      JSON.stringify(action),
      new IncompatibleNative("Missing attempt budget receipt"),
    );
}

export type Reason = "retry" | "redirect" | "reconcile" | "cancel";
export async function followup(call: Call, parent: Request, reason: Reason, child: Request) {
  const { request, capture } = parent.member(0);
  if (
    parent.declaration.protocol !== child.declaration.protocol ||
    ("grpc" in request && reason !== "retry")
  )
    throw new TypeError("Invalid Exchange followup");
  const action = {
    followup: {
      parent: capture,
      reason,
      first: child.member(0),
      parent_http_route: "http" in request ? request.http.route : null,
    },
  };
  const result = await send(call, action);
  if (
    !("lineage" in result) ||
    result.lineage.parent !== capture.id ||
    result.lineage.child !== action.followup.first.capture.id ||
    result.lineage.decision.reason !== reason ||
    result.lineage.ordinal < 2
  )
    throw new Uncertain(JSON.stringify(action), new IncompatibleNative("Foreign Exchange lineage"));
  const link = result.lineage;
  return Object.freeze({
    root: nativeWide(link.root),
    parent: nativeWide(link.parent),
    child: nativeWide(link.child),
    ordinal: link.ordinal,
    reason,
    policy: nativeWide(link.decision.policy),
    policyRevision: nativeWide(link.decision.revision),
    rootDigest: link.root_digest,
    parentDigest: link.parent_digest,
    childDigest: link.child_digest,
    requestDigest: link.decision.context,
    rootInput: JSON.stringify(link.root_input),
  });
}

type Refusal = NonNullable<
  Extract<CaptureResult, { preparation_failure: unknown }>["preparation_failure"]
>;

export function failure(value: Refusal, original: Declaration) {
  const wire = original.wire();
  const diagnostic = value.diagnostic;
  if (
    diagnostic.code !== "exchange.preparation_failed" ||
    diagnostic.stage !== "prepare" ||
    diagnostic.outcome !== "not_applicable" ||
    diagnostic.evidence !== "domain_status" ||
    diagnostic.identity?.domain !== "exchange" ||
    diagnostic.identity.id !== wire.id ||
    !isDeepStrictEqual(value.input, wire.input)
  )
    throw new IncompatibleNative("Foreign capture preparation evidence");
  return Object.freeze({
    declaration: digest(value.declaration),
    proposal: digest(value.proposal),
    input: JSON.stringify(value.input),
    diagnostic: structuredClone(diagnostic),
  });
}
export type PreparationFailure = ReturnType<typeof failure>;
export class PreparationRefused extends TransitError {
  readonly failure: PreparationFailure;
  constructor(failure: PreparationFailure) {
    super("Exchange preparation was refused", {
      phase: "prepare",
      code: failure.diagnostic.code,
      diagnostic: failure.diagnostic,
    });
    this.failure = failure;
  }
}

export async function preparationFailure(call: Call, original: Declaration) {
  const result = await call({ preparation_failure: original.wire() });
  if (!("preparation_failure" in result))
    throw new IncompatibleNative("Missing preparation evidence");
  return result.preparation_failure === null ? null : failure(result.preparation_failure, original);
}

export async function prepareMember(call: Call, request: Request, ordinal: number) {
  const action = { prepare: request.member(ordinal) };
  const result = await send(call, action);
  if ("preparation_failure" in result && result.preparation_failure !== null) {
    let refusal;
    try {
      refusal = failure(result.preparation_failure, request.declaration);
    } catch {
      throw new Uncertain(
        JSON.stringify(action),
        new IncompatibleNative("Invalid preparation evidence"),
      );
    }
    throw new PreparationRefused(refusal);
  }
  if (
    !("prepared" in result) ||
    result.prepared.ordinal !== ordinal ||
    !/^[a-f0-9]{64}$/.test(result.prepared.declaration)
  )
    throw new Uncertain(
      JSON.stringify(action),
      new IncompatibleNative("Invalid capture member receipt"),
    );
  return Object.freeze({ ...result.prepared });
}

export function outcome(result: BehaviorResult) {
  if (!("outcome" in result)) throw new IncompatibleNative("Missing Exchange outcome");
  const value = result.outcome;
  const terminal = value.terminal === null ? null : Object.freeze({ ...value.terminal });
  if (
    (terminal !== null && terminal.ordinal + 1 !== value.coverage.members) ||
    (value.disposition === "observed" &&
      (terminal === null || value.effect === null || value.attempt === null))
  )
    throw new IncompatibleNative("Incomplete Exchange outcome");
  return Object.freeze({
    declaration: digest(value.capture),
    disposition: value.disposition,
    effect: value.effect === null ? null : nativeWide(value.effect),
    attempt: value.attempt === null ? null : nativeWide(value.attempt),
    coverage: coverage(value.coverage),
    terminal,
    failure:
      value.failure === null
        ? null
        : Object.freeze({
            reason: value.failure.cause.reason,
            prefix: coverage(value.failure.prefix),
          }),
  });
}
