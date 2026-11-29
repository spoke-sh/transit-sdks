import { tableFromIPC, type Table } from "apache-arrow";
import { IncompatibleNative } from "@transit/client";
import { Page } from "./unified.ts";

/** Keep nested cell states and alternatives; do not coerce them into nullable scalars. */
export function unifiedToArrow(page: Page): Table {
  if (!(page instanceof Page)) throw new TypeError("Expected an owned unified page");
  const table = tableFromIPC(page.ipc);
  if (table.numRows !== page.rows) throw new IncompatibleNative("Arrow row coverage changed");
  return table;
}
