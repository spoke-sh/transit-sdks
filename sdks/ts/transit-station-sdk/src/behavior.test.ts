import assert from "node:assert/strict";
import test from "node:test";
import { Busy, HandlerError, ResourceRef, TurnExpired, UnknownOutcome } from "@transit/client";
import { Binding, BehaviorSession, Uncertain, type Callback } from "./behavior.ts";
import { Scope, Connection } from "./catalog.ts";
import type { BehaviorAction, BehaviorResult } from "./wire.ts";

const scope = new Scope(new ResourceRef(1, 2), 3n);
const connection = new Connection(scope, 4, 1n);
function object(id: bigint) {
  return { object: { scope, branch: 1n, objectId: id }, revision: 1n, digest: "ab".repeat(32) };
}
const binding = Binding.declare(
  {
    connection,
    principal: 5,
    namespace: 1n,
    pid: 6n,
    code: 7,
    behavior: "ec".repeat(32),
    control: object(1n),
    state: object(2n),
    table: object(3n),
    tableName: "items",
    inbox: { interpretation: object(4n), index: 0 },
    journal: { interpretation: object(5n), index: 0 },
    outbox: { interpretation: object(6n), index: 0 },
    leaseMs: 100n,
    limits: { bytes: 65536n, reads: 8, writes: 8, outputs: 4 },
    protocol: "envelope",
    transaction: {
      residentBytes: 65536n,
      workspaceBytes: 131072n,
      participants: 5n,
      statements: 32n,
      savepoints: 1,
    },
    mailboxes: [],
    maxConflictRetries: 2,
  },
  5n,
  1n,
);
const bind = JSON.parse(binding.save());
test("provider activations carry their exact executable across binding recovery", () => {
  const provider = structuredClone(bind);
  provider.actor.workload_policy = "provider_activation";
  assert.throws(() => Binding.restore(JSON.stringify(provider)), /activation/);
  provider.activation.workload = "ab".repeat(32);
  assert.deepEqual(JSON.parse(Binding.restore(JSON.stringify(provider)).save()), provider);
  provider.actor.workload = provider.activation.workload;
  assert.throws(() => Binding.restore(JSON.stringify(provider)), /activation/);
  provider.actor.workload_policy = "fixed";
  provider.activation.workload = "cd".repeat(32);
  assert.throws(() => Binding.restore(JSON.stringify(provider)), /activation/);
});
const ready = {
  scope: { handle: "1", declaration: "cd".repeat(32), principal: "5", generation: "1", turn: "2" },
  claim_turn: "1",
  source: {
    target: bind.actor.inbox,
    operation: { scope: bind.actor.connection.scope, principal: 5, operation: "9" },
    ordinal: 0,
  },
  kind: "cast" as const,
  correlation: "0",
  origin: { external: "5" },
  input: { base64: "YWJj" },
};
const key = new Uint8Array([1]);
async function session(dispatch: (action: BehaviorAction) => Promise<BehaviorResult>) {
  return BehaviorSession.bind(async (action) => {
    if ("bind" in action) return { done: {} };
    if ("open" in action) return { ready };
    return dispatch(action);
  }, binding);
}
test("a settled callback owns its bytes and expires after the original finish", async () => {
  let settled = 0;
  const runner = await session(async (action) => {
    if ("apply" in action) {
      assert.deepEqual(action.apply.scope, ready.scope);
      return { value: { base64: "AAE=" } };
    }
    assert.ok("finish" in action);
    settled++;
    return { result: "committed" };
  });
  let saved!: Callback;
  assert.equal(
    await runner.step(async (turn) => {
      saved = turn;
      assert.deepEqual(turn.input.body, Uint8Array.from([97, 98, 99]));
      assert.deepEqual(await turn.get(key), Uint8Array.from([0, 1]));
    }),
    "committed",
  );
  assert.equal(settled, 1);
  assert.throws(() => saved.get(key), TurnExpired);
});
test("dropped and overlapping callback work joins before recording failure", async () => {
  const sequence: string[] = [];
  let resume!: () => void;
  const waiting = new Promise<void>((resolve) => {
    resume = resolve;
  });
  const runner = await session(async (action) => {
    if ("apply" in action) {
      await waiting;
      sequence.push("read");
      return { value: null };
    }
    assert.ok("fail" in action);
    sequence.push("fail");
    return { result: "blocked" };
  });
  await assert.rejects(
    runner.step((turn) => {
      void turn.get(key);
      assert.throws(() => turn.put(key, key), Busy);
      resume();
    }),
    HandlerError,
  );
  assert.deepEqual(sequence, ["read", "fail"]);
});
test("an uncertain commit keeps the binding and never re-enters the handler", async () => {
  let runs = 0;
  const runner = await session(async () => {
    throw new UnknownOutcome("lost finish reply", { phase: "finish" });
  });
  await assert.rejects(
    runner.step(() => {
      runs++;
    }),
    (error) => error instanceof Uncertain && error.binding.save() === binding.save(),
  );
  assert.equal(runs, 1);
});
test("saved bindings reject missing or foreign definitions", () => {
  assert.equal(Binding.restore(binding.save()).save(), binding.save());
  for (const definition of [undefined, "00".repeat(32)]) {
    const raw = JSON.parse(binding.save());
    raw.actor.definition = definition;
    assert.throws(() => Binding.restore(JSON.stringify(raw)));
  }
});
