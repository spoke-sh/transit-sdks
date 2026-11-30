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
  if (value.signed) {
    const reply = await client.send(retained.Prepared.restore(value.signed));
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
      "table",
    );
    const c = value.cursor;
    const cursor = c
      ? new retained.Cursor(BigInt(c.index), BigInt(c.rows), c.previous, c.done, c.basis, c.schema)
      : new retained.Cursor();
    const b = value.reference.secondary;
    let work;
    if (value.action === "cancel") {
      work = await client.prepareCancel(ref);
    } else if (b) {
      const second = new retained.Reference(
        ref.slot,
        BigInt(b.database),
        BigInt(b.schema),
        BigInt(b.table),
        "kv",
      );
      work = value.action === "status" ? await client.prepareStatus(ref, second) : await client.prepareReadPair(ref, second, cursor);
    } else {
      work = value.action === "status" ? await client.prepareStatus(ref) : await client.prepareRead(ref, cursor);
    }
    output = { signed: work.data };
  }
  console.log(JSON.stringify(output));
} finally {
  await client.close();
}
