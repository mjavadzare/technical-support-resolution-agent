# Continuing Resolve in Gemini web chat

Use [the web-chat prompt](gemini-webchat-prompt-fa.txt), rather than the [coding-agent prompt](gemini-start-prompt-fa.txt). The latter assumes a local tool with Git and command execution. Web chat receives a snapshot; it must return reviewable changes without claiming local execution.

## Prepare and attach

From a clean, committed checkout, run this standard-library-only command:

~~~powershell
.venv/Scripts/python.exe -X utf8 tools/export_webchat.py
~~~

It creates a new ignored `artifacts/gemini-webchat-<commit>/` directory and refuses to overwrite an existing export. It reads committed Git blobs, not working-directory files, and records the full source commit and SHA-256 of every copied file in `source/WEBCHAT-MANIFEST.json`. Commit intended changes before regenerating. The exporter makes no network requests and uploads nothing.

1. In a new Gemini web chat, choose **Add files > More uploads > Import code > Upload folder** and select the generated `source` folder. If moving it to another computer, extract `source.zip` first; choose the extracted folder, not a generic ZIP attachment containing hundreds of files.
2. Attach `01-CONTEXT.txt` as a regular file. Paste the contents of `00-START-HERE.txt` into the message and submit.
3. Check that Gemini identifies the snapshot commit and two specific implementation facts with file paths before accepting proposed changes. If code-folder import is unavailable, attach the context and then only the individual source files it requests. The context file alone is not the application source.

The upload path is documented by [Gemini Apps file help](https://support.google.com/gemini/answer/14903178?hl=en). Availability can depend on the account or host. This workflow does not assume a particular Neon integration. For the official Gemini GitHub import, a private repository requires a linked account with access; imports do not synchronize later changes, and the GitHub app cannot write to a repository. See [Google's GitHub import documentation](https://support.google.com/gemini/answer/16176929?hl=en). Keep this repository private; publishing it is unnecessary.

## What is inside

The source folder contains committed application code, tests, pinned dependencies, TypeScript sources and generated bundles, documentation and clinical authored evaluation evidence. No `.git` history, untracked files, `.env`, local databases, browser credentials, local artifacts, installed dependencies or real participant feedback are read from the working directory.

Support evaluation input/generator files under `evaluation/datasets/v1/` and historical support reports under `evaluation/reports/` are deliberately omitted to keep the separate support holdout out of model context. The manifest lists each omission. This is a partial source snapshot, not a replacement for the original clone; some support tests/evaluation commands need the original tracked files. Do not recreate missing holdout inputs, weaken tests or infer deletions from this export. Clinical C4 data remains the already-visible, provisional authored corpus described in the handoff.

Exporting tracked files is not a general secret scanner. Local environment/runtime paths are blocked; intentionally synthetic test values in committed fixtures remain. Review attachments before sending them to any external service. Never add local credentials or databases to make an imported snapshot runnable.

## Apply one small change at a time

Ask for a unified diff against the recorded source commit, relevant test commands and a suggested commit message. Save the raw diff, without Markdown fences, to a local ignored file such as `artifacts/gemini-step-01.patch`. On the original checkout, check `git status` and `git rev-parse HEAD`; the patch must target the same baseline and must not overwrite unrelated changes. For the first step from a clean checkout:

~~~powershell
git switch -c codex/gemini-continuation
git apply --check artifacts/gemini-step-01.patch
git apply artifacts/gemini-step-01.patch
git diff --check
git diff
~~~

Run each command only if the preceding command succeeds. Review the diff before applying it. If `git apply --check` fails, ask for a corrected patch against the current files instead of forcing it. Do not execute generated scripts without reviewing their actual contents.

Use the [handoff's verification commands](agent-handoff.md#verification-from-the-repository-root), selecting meaningful checks for the change. Frontend changes require `npm run build` before bundle checks, and `npm test` before Python tests. Run checks on the original authorized checkout with its installed dependencies. A proposed command is not a passed test. Record actual outcomes, update the handoff, inspect `git status`, stage only reviewed paths, commit and push verified work incrementally. Generated clinical evidence needs a clean source commit and a fresh output directory, as described in the handoff.

After each commit, share the new SHA, actual test summary and changed source files with Gemini; re-import a fresh export when needed. The previous attachment stays stale. Do not run another coding assistant as a concurrent writer on this checkout.
