# Dataset v1

This synthetic dataset contains 60 authored fixtures grouped into 20 semantic templates. Template variants belong to one split only: 30 development cases (10 templates), 15 validation cases (5 templates), and 15 holdout cases (5 templates).

Variants within a template test input, timing, or evidence differences; they are not independent real-world root causes. Report template counts alongside case counts. The default benchmark executes development and validation only. Loading and validating the holdout schema does not execute the holdout candidate evaluation.

`setup` and `tool_faults` are harness configuration. `oracle` contains authored labels and hand-calculated reference reports. Candidates receive only a ticket-bound tool client and decision time; they do not receive the fixture, template, split, or oracle fields. This is an interface boundary within a trusted evaluation process, not an adversarial code sandbox.

Times are relative to a per-case decision clock. Worker observations and tool faults are explicitly synthetic. Retry recommendations do not create approvals, actions, or new processing attempts.

The independent oracle compares recommendations with labels, stored evidence, real job state, report identity, and authored reference content. Input-validation cases expect the actual validator field. The first published report preserves holdout by excluding it; running it later must be declared as holdout consumption and cannot support repeated tuning against that same set.

The dataset SHA-256 covers the exact bytes of `cases.json`. Changes require a dataset version decision and a new result manifest. Published synthetic fixtures are author-known and must not be described as an unseen external benchmark.
