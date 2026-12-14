"use strict";
// Reads only synthetic test DTOs from stdin; never echoes response values.
const fs = require("node:fs");
const schemas = require("../.frontend-test/contracts.cjs");
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const failures = cases.flatMap(({ name, schema, data }) => {
  const result = schemas[schema].safeParse(data);
  return result.success ? [] : [{ name, issues: result.error.issues.map(({ path, code }) => ({ path, code })) }];
});
process.stdout.write(JSON.stringify({ checked: cases.length, failures }));
process.exitCode = failures.length ? 1 : 0;
