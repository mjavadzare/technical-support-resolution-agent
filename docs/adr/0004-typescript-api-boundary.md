# 0004: Typed operator interface and runtime API contracts

Status: accepted. Supersedes the buildless implementation choice in ADR 0003; its authentication and human-review boundaries still apply.

The operator workspace now includes nullable investigation results, immutable input lineage, approvals, concurrent polling and five languages. Mistakes in these response shapes can misrepresent a proposal or verification result. TypeScript belongs at this browser/API boundary; Python services continue to own policy, persistence and execution.

Use strict TypeScript with unchecked-index and exact-optional checks. Infer response types from Zod schemas and validate identity, queue, detail, pilot and language-catalog reads at runtime. Bind an authorized proposal to its approving decision, hash and version; reject mismatched ticket/job references and contradictory report proofs. Keep additive replacement-history fields for the raw audit view. A schema fault disables mutations until a valid response for that endpoint arrives. The backend still rechecks every permission and invariant.

The interface retains same-origin requests, memory-only tokens, abort/session guards, text-only rendering of user content and separate approval/execution. Capture request context before asynchronous work. Do not persist credentials in browser storage.

esbuild produces one self-contained browser bundle, including required third-party license notices. Commit this generated bundle so Python-only demo reviewers need no Node installation. CI recompiles and checks byte equality. Docker builds it in a Node stage and copies the result to the Python image; Node and npm are absent from the final runtime.

No React, separate frontend server or TypeScript backend is introduced: none is needed for the present operator workflow. Reconsider a component framework when shared components or interaction complexity justify migration.

Validation combines adversarial schema tests, exact multilingual formatting tests and cross-runtime checks against actual Django API responses through approval, execution, paused investigation and corrected-input states. These establish interface compatibility, not model quality.
