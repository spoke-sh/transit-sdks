import { readFileSync } from "node:fs";
import { Credential, ResourceRef } from "@transit/client";
import { catalog, retained } from "@transit/station";

const value = JSON.parse(readFileSync(0, "utf8"));
const { url, result, seed, connection: c } = value.config;
const scope = new catalog.Scope(
  new ResourceRef(c.scope.realm, c.scope.resource),
  BigInt(c.scope.catalog),
);
const client = await retained.Client.open(
  { url, profile: "native_v1", timeoutMs: 30000 },
  new Credential(c.scope.realm, c.principal, seed),
  new catalog.Connection(scope, c.audience, BigInt(c.branch), c.role ?? undefined),
  result,
);
try {
  let output;
  if (value.action === "prepare_select") {
    const ids = {
      release: null,
      ...Object.fromEntries(Object.entries(value.operations).map(([k, id]) => [k, BigInt(id)])),
    };
    const work = await client.prepareSelect(
      JSON.stringify(value.queue),
      JSON.stringify(value.source),
      value.sql,
      value.parameters.map((v) => ({ kind: "boolean", value: v })),
      ids,
    );
    const ref = work.reference;
    output = {
      saved: work.saved,
      reference: {
        slot: JSON.parse(ref.slot),
        kind: ref.kind,
        authority: {
          database: ref.database.toString(),
          schema: ref.schema.toString(),
          table: ref.objectId.toString(),
        },
      },
    };
  } else if (value.signed) {
    let reply;
    try {
      reply = await client.send(retained.Prepared.restore(value.signed));
    } catch (error) {
      if (!value.awaiting_job || !["QueryNotFound", "NotFound"].includes(error.code)) throw error;
      output = { pending: true };
    }
    if (reply !== undefined)
      output =
        typeof reply === "string"
          ? { phase: reply }
          : {
              commitments: reply.commitments,
              arrow: Buffer.from(reply.arrow).toString("base64"),
              count: reply.rows,
              total: reply.total?.toString() ?? null,
              cursor: {
                ...reply.cursor,
                index: reply.cursor.index.toString(),
                rows: reply.cursor.rows.toString(),
              },
            };
  } else {
    const { slot, authority: a } = value.reference;
    const ref = new retained.Reference(
      JSON.stringify(slot),
      BigInt(a.database),
      BigInt(a.schema),
      BigInt(a.table),
      value.reference.kind ?? "table",
    );
    const c = value.cursor;
    const cursor = c
      ? new retained.Cursor(BigInt(c.index), BigInt(c.rows), c.previous, c.done, c.basis, c.schema)
      : new retained.Cursor();
    const b = value.reference.secondary;
    let work;
    if (value.action === "publish_select") {
      const receipt = await client.publishSelect(new retained.SelectPublication(value.saved, ref));
      output = {
        operation: receipt.operation.toString(),
        first: receipt.first.toString(),
        next: receipt.next.toString(),
        accepted: {
          partition: receipt.accepted.partition.toString(),
          next_lsn: receipt.accepted.nextLsn.toString(),
        },
      };
    } else if (value.action === "cancel") {
      work = await client.prepareCancel(ref);
    } else if (b) {
      const second = new retained.Reference(
        ref.slot,
        BigInt(b.database),
        BigInt(b.schema),
        BigInt(b.table),
        "kv",
      );
      work =
        value.action === "status"
          ? await client.prepareStatus(ref, second)
          : await client.prepareReadPair(ref, second, cursor);
    } else {
      work =
        value.action === "status"
          ? await client.prepareStatus(ref)
          : await client.prepareRead(ref, cursor);
    }
    if (work) output = { signed: work.data };
  }
  console.log(JSON.stringify(output));
} finally {
  await client.close();
}
