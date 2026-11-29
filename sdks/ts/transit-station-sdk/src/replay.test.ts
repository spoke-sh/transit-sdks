import assert from "node:assert/strict";
import test from "node:test";
import { Busy, Closed, IncompatibleNative } from "@transit/client";
import { Reader, Reference } from "./replay.ts";
import contract from "./contract.json" with { type: "json" };
import type { ReplayResult } from "./wire.ts";

const { definition } = contract;
const scope = { realm: 1, resource: 2, catalog: "3" };
const state = {
  object: { scope, branch: "1", object: "7" },
  revision: "1",
  digest: "ab".repeat(32),
};
const stream = { definition, interpretation: state, partition: 0 };
const capture = {
  definition,
  namespace: "1",
  state,
  stream,
  stream_name: "transcript",
  id: "cd".repeat(32),
  writer: "1",
  pid: "2",
  input: { target: stream, operation: { scope, principal: 1, operation: "1" }, ordinal: 0 },
  protocol: 1,
  caller_protocol: "envelope",
  endpoint: "ef".repeat(32),
  policy: "ab".repeat(32),
  deadline_ms: "345",
  limits: { segment_bytes: 1024, capture_bytes: "8192", segments: 8 },
};
const chain = "de".repeat(32);
const reference = Reference.restore(JSON.stringify({ capture, chain }));
const coverage = { members: 1, bytes: "2", chain };
const member: ReplayResult = {
  member: { ordinal: 0, kind: { grpc: "response_body" }, bytes: { base64: "AAE=" } },
};
const terminal: ReplayResult = {
  complete: {
    coverage,
    terminal: {
      grpc: {
        status: 0,
        sent_messages: 1,
        received_messages: 1,
        sent_bytes: "1",
        received_bytes: "2",
        half_closed: "yes",
      },
    },
  },
};
test("replay returns ordered owned bytes and verifies the terminal before closing", async () => {
  const steps: ReplayResult[] = [member, terminal];
  const reader = await Reader.open(
    async (action) => {
      if ("open" in action) return { opened: { scope: "1", coverage } };
      if ("close" in action) return { closed: {} };
      assert.equal(action.next, "1");
      return steps.shift()!;
    },
    reference,
    "captured",
  );
  assert.equal(reader.completion, undefined);
  const pending = reader.read();
  await assert.rejects(reader.close(), Busy);
  assert.deepEqual(await pending, {
    kind: "member",
    ordinal: 0,
    part: { grpc: "response_body" },
    data: new Uint8Array([0, 1]),
  });
  assert.deepEqual(await reader.read(), {
    kind: "complete",
    protocol: "grpc",
    status: 0,
    coverage: { ...coverage, bytes: 2n },
  });
  await assert.rejects(reader.read(), Closed);
  await reader.close();
});
test("foreign definitions, gaps, changed chains and incomplete prefixes reject", async () => {
  assert.throws(() =>
    Reference.restore(
      JSON.stringify({ capture: { ...capture, definition: "00".repeat(32) }, chain }),
    ),
  );
  for (const first of [
    terminal,
    { member: { ...member.member, ordinal: 1 } },
    { member: { ...member.member, bytes: { base64: "////" } } },
  ]) {
    const reader = await Reader.open(
      async (action) =>
        "open" in action
          ? { opened: { scope: "9", coverage } }
          : "next" in action
            ? first
            : { closed: {} },
      reference,
      "require_unredacted",
    );
    await assert.rejects(reader.read(), IncompatibleNative);
    assert.equal(reader.completion, undefined);
    await reader.close();
  }
  let closed = false;
  await assert.rejects(
    Reader.open(
      async (action) => {
        if ("open" in action)
          return { opened: { scope: "2", coverage: { ...coverage, chain: "aa".repeat(32) } } };
        closed = true;
        return { closed: {} };
      },
      reference,
      "captured",
    ),
    IncompatibleNative,
  );
  assert.equal(closed, true);
});
