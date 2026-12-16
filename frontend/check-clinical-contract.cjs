"use strict";
const fs = require("node:fs");
const schemas = require("../.frontend-test/clinical-contracts.cjs");
async function main() {
  const cases = JSON.parse(fs.readFileSync(0, "utf8")), failures = [];
  for (const { name, schema, data, detail, identity, rejects = false } of cases) {
    let valid = false;
    try {
      const parsed = schemas[schema].parse(data);
      if (schema === "clinicalDetailSchema") await schemas.verifyClinicalDetail(parsed);
      if (schema === "clinicalExportSchema") await schemas.verifyExport(parsed, schemas.clinicalDetailSchema.parse(detail));
      if (schema === "extractionSchema") await schemas.verifyExtraction(parsed, schemas.clinicalDetailSchema.parse(detail));
      if (schema === "clinicalFhirExportSchema") await schemas.verifyFhirExport(parsed, schemas.clinicalDetailSchema.parse(detail));
      if (schema === "clinicalAuditListSchema") await schemas.verifyAuditList(parsed, schemas.clinicalIdentitySchema.parse(identity));
      if (schema === "clinicalGovernanceSchema") await schemas.verifyGovernance(parsed);
      valid = true;
    } catch { /* Never echo source text, credentials or response values. */ }
    if (valid === rejects) failures.push(name);
  }
  process.stdout.write(JSON.stringify({ checked: cases.length, failures }));
  process.exitCode = failures.length ? 1 : 0;
}
main().catch(() => { process.stderr.write("Clinical contract check failed."); process.exitCode = 1; });
