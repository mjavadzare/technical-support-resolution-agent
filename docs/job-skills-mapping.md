# Job requirements mapped to concrete project evidence

Reviewed 2026-12-14. This maps engineering work to the supplied advertisements; it does not claim every qualification, guarantee employment or establish clinical readiness.

The additional maintainer-supplied TU/e OHS-IMPACT postdoctoral advertisement is covered in [the clinical data-infrastructure mapping](clinical-data-infrastructure.md). C1 implements the first relevant ingestion, provenance and quality controls; multimodal interpretation and federation are not claimed.

Sources: [Anthropic, Model-to-Product Behavior Engineering](https://job-boards.greenhouse.io/anthropic/jobs/5487188008), [Highlight, AI Engineer](https://jobvision.ir/jobs/1653579/) and the maintainer-provided text of [TU Delft HBC PhD](https://www.linkedin.com/jobs/view/4500249855/). Anthropic and Jobvision were read on their original pages. LinkedIn redirected to login, so the supplied copy is the evidence for that listing. Listings can change or close.

| Skill requested | Current evidence | Next justified use / remaining gap |
| --- | --- | --- |
| Anthropic: behavior evaluations, validated graders, regression/launch evidence | Independent oracle, authored split dataset, paired [review gates](regression-gates.md), source/grader fingerprints, CI | Live-model comparison and a larger independently designed benchmark; no launch-quality claim from rules/mocks |
| Anthropic: turn quality findings into product/harness fixes | Evidence-linked proposals, independent report checks, actual API-to-TypeScript lifecycle checks | Track reproducible failures through fix and frozen-case retest; external feedback remains open |
| Anthropic: Python, testing, CI/CD, production ownership | Django/Celery/PostgreSQL, recovery/idempotency, Docker TLS/backup/restore checks | Hosted observation, real incident response and operator feedback are still unmeasured |
| Highlight: LLM tool calling, prompts, evaluation datasets | Bounded investigator, typed tools, explicit budgets, independent oracle | Real provider/model quality under the same rubric; paid API access remains deferred |
| Highlight: provider reliability, fallback, cost/latency | Timeout/error persistence, unknown-outcome reconciliation, usage ledger, explicit unavailable measurements | Measure p50/p95 and actual cost with a justified task; manual-review fallback must remain explicit |
| Highlight: voice, GPU inference, fine-tuning | Not implemented; not needed for CSV recovery | Consider voice for a validated accessibility workflow; serving/training only after baseline errors and hardware/cost justify it |
| TU Delft: incomplete information, traceability and coordinated proposals | Scoped observations, uncertainty, human approval, immutable lineage | Clinical document conflicts and role coordination; domain-specific experiments require new data/rubric |
| TU Delft: scientific experiments and software prototypes | Frozen context experiment, template-level comparison, reproducible reports | Clinician-reviewed study; no claim of a research publication or PhD qualification |
| TU Delft: building digital twins, physics-informed models, GNN/RL | Not implemented | Outside the selected clinical referral scope; adding these would not serve a demonstrated requirement |
| TypeScript: practical full-stack engineering | Strict browser source, runtime schemas, protected asynchronous context and Docker build stage | Document/source review interface in the clinical module; no duplicate backend stack |

TypeScript is our architecture choice for the operator interface; it was not attributed as a requirement of these advertisements. A second agent, framework, knowledge graph or fine-tuning pipeline needs measured task value before adoption. The [clinical direction](clinical-direction.md) now replaces the proposed building-domain extension.

For interviews, explain one concrete failure boundary and reproduce its evidence: an approval tied to an exact hash/version, an uncertain execution reconciled without another attempt, a source mismatch rejected at the UI boundary, or a regression scorecard that refuses an unjustified promotion. Distinguish implemented controls, synthetic evidence, measured operational behavior and planned clinical work.
