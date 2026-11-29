#!/usr/bin/env node
import { readFile } from "node:fs/promises";
import { Credential } from "@transit/client";
import { behavior, catalog } from "@transit/station";
import { TableService } from "./query.ts";
import { Counter, Requester } from "./counter.ts";

const [path, role, flag, count] = process.argv.slice(2);
if (
  !path ||
  (role !== "service" && role !== "requester" && role !== "table") ||
  (flag !== undefined && flag !== "--commits")
)
  throw new TypeError("Usage: transit-node-counter CONFIG service|requester|table [--commits N]");
let remaining = count === undefined ? 1 : Number(count);
if (!Number.isSafeInteger(remaining) || remaining < 1)
  throw new TypeError("--commits must be positive");
const value = JSON.parse(await readFile(path, "utf8"));
const binding = behavior.Binding.restore(JSON.stringify(value.binding));
const peer = behavior.Binding.restore(JSON.stringify(value.peer_binding));
const connection = binding.connection;
const client = await catalog.Client.open(
  {
    url: value.url,
    profile: "native_v1",
    serviceUrl: value.service_url,
    timeoutMs: value.timeout_ms,
  },
  new Credential(connection.scope.resource.realm, Number(binding.principal), value.seed_file),
  connection,
);
try {
  const session = await client.bindBehavior(binding);
  const handler = {
    service: () => new Counter(peer),
    requester: () => new Requester(peer),
    table: () => new TableService(binding),
  }[role]();
  await session.bootstrap();
  while (remaining > 0) {
    let claim: bigint | undefined;
    const outcome = await session.step(async (turn) => {
      claim = turn.input.claimTurn;
      await handler.handle(turn);
    }, "stop");
    if (outcome === "recovering") continue;
    if (outcome !== "committed")
      throw new Error("Resolve the original turn through the saved binding: " + outcome);
    if (claim !== undefined) await session.releaseInput(claim);
    console.log(JSON.stringify({ claim_turn: claim?.toString(), outcome }));
    remaining--;
  }
} finally {
  await client.close();
}
