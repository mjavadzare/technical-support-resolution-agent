# C2 engineering validation

The implemented workflow is a synthetic engineering sandbox. No real clinician participated and no clinical correctness, patient benefit, reviewer-time saving, multilingual medical quality or deployment readiness is established.

## Automated checks

The original workflow observation references 46879fb21972228dc70cf5cbe9a924afe255488a. The native-download follow-up and final CI source are recorded separately in the [reference evidence](evidence/clinical-c2-v1/README.md), preserving the earlier observation without relabeling it.

The final implementation revision 5975852b2171597c9ea4e0fb2d3eb622e4d237d8 passed [CI run 49397677161](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49397677161): all three jobs succeeded, including 294 Python tests on PostgreSQL, 10 Node tests and 41 production-container checks. Backup/restore and the ordinary support worker flows passed with no model requests.

Local SQLite execution passed 294 Python tests with 14 PostgreSQL-only skips, and 10 Node tests. CI uses PostgreSQL and runs the lock/constraint checks. The clinical serializer test validates 50 actual API responses and intentional corruptions across English, Persian, Dutch, German and Japanese; these are correlated contract checks, not 50 independent clinical cases. Node checks include exact Unicode/canonical hashing. Ruff, strict TypeScript, generated-bundle parity and migration checks passed. The existing C1 acceptance demo still passes 171 checks over 15 authored examples with no model or network calls.

The four clinical PostgreSQL tests cover C1 import/completion contention, concurrent identical C2 source reviews/exports, and competing correction requests. Production checks verify both clinical API and browser routes return 404. Docker builds both browser bundles, while the ordinary support workflow remains intact.

## Browser observations

An automated actor used separate fictional coordinator and clinician-role accounts in an isolated local database. This is not a real clinician review or participant study.

1. Opened a Persian packet with an explicit missing referrer source; source acceptance stayed disabled.
2. Selected the literal source, retained the draft/note when switching Persian to Japanese, and created revision 2.
3. Inspected all four source links and recorded separate synthetic coordinator and clinician-role administrative reviews.
4. Prepared a checksummed export and verified that an explicit download link appeared. Switched through all five UI languages, including Persian RTL.
5. Corrected an attachment to create revision 3. Its reviews were empty; revision 2 retained both historical reviews and disabled export, including for the clinician role.
6. Disconnected and switched roles; the old detail panel was hidden and its title, sources and review text were cleared from the DOM.

The initial blob-link download event timed out in the Codex in-app browser. This observation is retained in report.json. Delivery was then changed to a same-origin attachment endpoint using a one-artifact signed HttpOnly cookie with a 60-second lifetime. The UI distinguishes preparing the artifact from downloading it. New API tests cover exact-artifact scope, expiry, cookie deletion, token revocation, role changes and a correction between preparation and download.

A separate, fully synthetic native-download fixture was prepared through the same services with automated coordinator and clinician-role reviews. The browser then prepared its export, clicked the same-origin link and returned an actual Downloads file path. The 4,720-byte saved JSON file was parsed and its canonical body hash matched the stored export. Its file SHA-256 was e40245bc5a99d068bab435c5b6abbedef2be1c7df08b47cbb406829629631b76 and body SHA-256 was 2a377d970a3fecb75bbb2339427a64b5e879f8101143b914a91d21afe4225af1. No real clinician participated. The native-download follow-up closes the earlier file-save validation item; it does not change the historical report's original observation.

C2 source/revision/review/export and native browser file-save paths are implemented and verified with synthetic data. Patient deployment, model extraction, FHIR/registry integration and governed approval migration remain outside this phase.
