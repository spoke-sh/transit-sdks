import { HandlerError } from "@transit/client";
import { behavior, relational } from "@transit/station";
import { queryServiceCodec } from "./codecs.ts";

/** The deployment declares the Table and binds it to the behavior. */
export class TableService {
  readonly #table: string;
  constructor(binding: behavior.Binding) {
    this.#table = '"' + binding.tableName.replaceAll('"', '""') + '"';
  }
  async handle(turn: behavior.Callback): Promise<void> {
    if (turn.input.kind !== "cast") throw new HandlerError("Expected a Table mutation cast");
    const change = queryServiceCodec.decode(turn.input.body);
    const parameter = (value: bigint) => ({
      type: { kind: "int64" as const },
      atom: { kind: "signed" as const, value },
    });
    if (change.kind === "delete") {
      await turn.table("DELETE FROM " + this.#table + " WHERE id = $1", [parameter(change.key)]);
    } else if (change.kind === "insert" || change.kind === "update") {
      const parameters = [
        parameter(change.key),
        change.value === null ? null : parameter(change.value),
      ];
      const sql =
        change.kind === "insert"
          ? "INSERT INTO " + this.#table + " (id, value) VALUES ($1, $2)"
          : "UPDATE " + this.#table + " SET value = $2 WHERE id = $1";
      await turn.table(sql, parameters);
    } else throw new HandlerError("Expected Insert, Update or Delete");
  }
}

/** The caller owns the retained query and can resume its original reference. */
export async function readRows(
  client: relational.Client,
  reference: relational.Reference,
  firstOrdinal: bigint,
  consume: (row: relational.Row) => Promise<void>,
): Promise<bigint> {
  let ordinal = firstOrdinal;
  while (true) {
    const page = await client.page(reference, ordinal);
    if (page.completeCoverage) return ordinal;
    if (!page.row) throw new Error("Missing retained query row");
    await consume(page.row);
    ordinal++;
  }
}
