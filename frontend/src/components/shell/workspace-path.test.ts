import assert from "node:assert/strict";
import { test } from "node:test";

import { workspaceOf } from "./workspace-path.ts";

test("workspaceOf reads the workspace from a workspace URL only", () => {
  assert.equal(workspaceOf("/w/12"), 12);
  assert.equal(workspaceOf("/w/12/invoices/3"), 12);
  assert.equal(workspaceOf("/w/12abc"), null);
  assert.equal(workspaceOf("/cases"), null);
  assert.equal(workspaceOf("/w/"), null);
});
