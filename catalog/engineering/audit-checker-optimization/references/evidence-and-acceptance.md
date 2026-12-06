# Evidence, OCR/LLM and acceptance

## Evidence and reading contract

Prefer the project's existing evidence types and interfaces; this is a checklist, not a required new schema. For each decisive observation retain the original version/identity, original locator, raw excerpt/value, field role and scope, any normalization and its basis, and reading method. For absence, also retain the verified search scope and why it is complete enough. For a derived match, retain both operands and the relationship evidence. If an OCR copy loses exact cell coordinates, retain the original page/region and state the precision honestly. Distinguish zero and false from blank.

A bounded model request can return a list of observations like: requested role; state observed/unreadable/conflicting; original text; page/region or table/cell; and explicitly stated relationships to other observations. The program knows the input file and range; do not trust an invented locator. Validate returned shape and cite only what actually appears in the supplied region. If literal readback is impossible for a scan, bind observations to the original image region, retain that limitation and use targeted independent reread or human inspection for decisive low-confidence facts. Agreement between two readings is not proof of correctness.

Use OCR for text/coordinates, vision for spatial relationships, and an LLM for text or visual context only when it can add evidence that is missing from cheaper, reliable sources. Do not send the reference label or inferred answer. Treat source documents and model outputs as data, not instructions. Do not guess empty fields, normalize away incompatible units, infer approval from decorative marks, or conflate material item numbers with drawing references. Bound work by document/region, cache with versioned inputs, and share extracted facts, not clause verdicts. Respect the selected production endpoint, privacy constraints and call budget; report cost and latency separately.

## Small but discriminating tests

Make the asserted remediation depend on evidence, not on the benchmark answer. Prefer a paired positive/negative and one unseen original or format. Start at recognition/admission when that is part of the changed behavior. Use synthetic controlled variants to isolate a point and independent real samples to check natural variation; label them correctly.

| Claimed improvement | Scenario that must pass | Control that must not falsely pass |
|---|---|---|
| Robust table reading | Insert title pages or repeat headers mid-table; original records survive | A header is not a finding; unread continuation cannot establish a missing row |
| Evidence-based pairing | Same subject with a sanctioned alias and unique local relationship | Similar names, close identifiers, or equal specs with two plausible owners do not settle identity |
| Domain vocabulary | An approved alias works in its authorized scope, with independently confirmed identity | The same alias outside that scope does not apply; explicitly different operations remain different; a literal-name rule rejects a different term even when conceptually equivalent |
| Study coverage | Explicitly names one target or both targets under a rule permitting that scope | Same measurement repeated without a target is not proof of both; a separate report-count rule is not replaced by coverage |
| Quantities and inspection | Read equivalent units/expressions where allowed; compare full specs or required intervals | Numeric equality with different units/roles and sampling below full inspection cannot pass |
| Spatial/negative evidence | Original image shows a clear mark bound to the right role, or an actual branch path | Nearby signature/icon, opposite branch, unread area or placeholder is not proof |
| Verdict and audit trail | One proven independent failure remains NG with other points pending; complete underlying findings survive a short summary | A count and sample rationale are not a complete issue list; a missing outcome is not a verdict |

For each change review three outputs independently:

1. **Decision:** scope, verdict, reason for exclusion or uncertainty, and correct independent findings.
2. **Evidence:** the original locator/value, inspected coverage, correct association and corrective action. Compare meaning, not full-text phrasing; independently investigate cases that agree in verdict but disagree on what to fix.
3. **Cost and reliability:** compare pages/requests, latency, failure modes and actionable evidence against the previous path. For stochastic extraction, report first-pass and bounded repeats separately with pinned tool/provider/model settings. A stitched result is not a first-pass result; synthetic/mocked execution does not establish live OCR or model behavior.

Check what the raw engine emits, what the benchmark exports, and what the recipient sees only to the extent needed for the claim. Use held-out inputs or deliberately edited counterexamples, not filename, row, vendor or answer-key conditions. Freeze evaluation cases independently of the implementation. If no independent holdout or real run is authorized or available, state what remains unverified. Stop when the cause and acceptance evidence are resolved, or a bounded test cannot resolve it without new source/policy/access. Do not relabel to meet a score.
