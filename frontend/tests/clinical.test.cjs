"use strict";
const { test } = require("node:test"), assert = require("node:assert/strict");
const { canonicalJSON, digest, packetSchema, evidenceSchema } = require("../../.frontend-test/clinical-contracts.cjs");
const { createHash } = require("node:crypto");
test("canonical clinical hashes preserve Persian joiners, Japanese and astral characters", async () => {
  const expected = '{"a":"فارسی\\n日本語😀","b":null}';
  assert.equal(canonicalJSON({b:null,a:"فارسی\n日本語😀"}), expected);
  assert.equal(await digest({b:null,a:"فارسی\n日本語😀"}), createHash("sha256").update(expected).digest("hex"));
});
test("source maps retain explicit unknowns and reject incomplete or extra citation keys", () => {
  const unknown = {patient_id:null,referrer:null,receiving_service:null,authored_on:null};
  assert.deepEqual(evidenceSchema.parse(unknown), unknown);
  assert.equal(evidenceSchema.safeParse({...unknown,referrer:{document_id:"SYN-DOC-001",start:true,end:3,document_sha256:"a".repeat(64)}}).success,false);
  assert.equal(evidenceSchema.safeParse({referrer:null}).success,false);
  assert.equal(packetSchema.safeParse({classification:"real_patient"}).success,false);
});
