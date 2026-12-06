---
name: audit-checker-optimization
description: Optimize evidence-based document audit checkers and their independent references without overfitting benchmark labels. Use when given originals, rules, established facts, checker runs, human or model references, feedback, or unanswered business questions to diagnose disagreements, improve OCR/LLM evidence reading, refine business-approved terminology, or validate more robust audit decisions.
---

# Audit Checker Optimization

Improve the checker against the applicable rule and the original, not against a target agreement score. The checker decides; OCR and LLMs read or locate evidence. A business owner decides unresolved policy. An independent reference is another judgment to verify, not an implementation input or ground truth by default.

Start in the product checkout. Select review (read-only), probe (bounded evidence collection), or implementation from the request; mixed cases may advance independently. Invoking the skill does not grant write, spend, disclosure or publication authority.

## 1. Fix the evaluation scope

Use the project's existing alias, clarification, rule-authoring and independent-reference workflows when present. This skill coordinates them; it does not replace their source of truth, create another vocabulary or rule register, or feed checker results into a rule-rewrite step that only accepts approved decisions.

Read repository instructions and pin the actual version of each relevant artifact: signed rules, separately approved working draft, checker/reader, model/OCR configuration, benchmark, and batch manifest. Identify each case by batch, file bytes (hash), rule ID and applicable scope. Include related documents and their part, role, dates and membership when needed. Same file bytes in two batches can yield different results. Same filename or suffix does not prove same file or part. Compare only like-for-like, and record when the older package or exact rule is not available.

Inputs can be incomplete: use any provided originals, facts, feedback or run logs to shrink the uncertainty; do not fabricate missing evidence or halt unrelated work. Keep four distinct records:

- **Original facts:** exact values, field roles, locations and what was or was not inspected. A stated fact with no original available is attributed to its source, not promoted to an observed fact.
- **Binding policy:** approved, applicable rules, their definitions, exceptions, required source and prioritization. Drafts, examples and industry practices inform questions; they do not silently change the rule.
- **Execution:** raw checker results, reading/OCR/LLM outputs, technical errors and what reached the final report.
- **Reference or feedback:** verdict, rationale, version, provenance and whether independently reviewed. A matching verdict is not necessarily a matching defect or a correct reason.

Start with [triage and business questions](references/triage.md) for a feedback batch or an ambiguous rule. Use [evidence and acceptance](references/evidence-and-acceptance.md) when changing a checker or reference.

## 2. Locate the first failure before choosing a fix

Compare a few decisive examples from reference, checker and underlying originals, **including same-verdict cases**. Trace recognition/admission → scope → fact extraction → association → rule evaluation → output. Read saved raw runs before rerunning anything. Confirm whether a missing fact is actually absent from the original, lost by the reader, or omitted by the exporter. Identify where each case first diverges:

| Cause | Action |
|---|---|
| Wrong input, rules, batch, file version or admission | Repair the comparison or routing; count no-output separately. Do not reinterpret a rejected upload as a clause verdict. |
| Determinate evidence misread, discarded or attributed to wrong field/file | Fix the smallest reusable reader, binding, comparator or output path. Test an unrelated original, not just the triggering file. |
| Fully read originals and clear rule, but wrong outcome or inadequate rationale | Repair the checker or the independent reference, whichever is wrong. Correct a reference with original evidence and an explicit review, not because the checker disagrees. |
| Original fact is missing, unread, conflicting, or can bind to multiple targets | Keep these states distinct. Try reading a relevant uninspected region before inferring absence. Preserve proven independent defects. |
| Facts are known but the rule does not decide among materially different interpretations | Prepare a closed, evidence-based question and invoke the approved clarification path. Do not let an LLM resolve policy or use a majority of labels. |

When reviewing another person's feedback, identify **their own correct, new contribution**, their correct but already covered contribution, unsupported claims and errors. Keep later discoveries from your own investigation separate. Quote only the snippet needed to show the distinction.

## 3. Use the lightest reader that can produce the fact

1. Prefer native structure: labels and field roles, table geometry, merged regions, XML, text layers, coordinates, checked boxes and image anchors. Look for structure and semantics, not fixed row or page numbers or sample filenames. A field-role alias is not permission to exchange different fields.
2. Use OCR for unreadable text/numbers and their positions; use bounded regional vision for relationships like arrows, signature placement and graphical marks. Use an LLM for context-dependent readings: e.g. what area is a header, which characteristics a report explicitly declares, or which operation a paragraph describes. Ask it to **show its evidence**, not to decide PASS/NG or equivalence policy.
3. Keep a thin, versioned **business-reviewed vocabulary/ontology**: concept, approved terms, explicit non-equivalences, scope and source/decision. Keep field-label aliases, concept equivalence and rule-level matching policies separate. A model can propose a term for review, never approve it. An approved concept relationship does not override a rule requiring the original name. Exact identities and technical quantities keep their own matching constraints.
4. Let deterministic logic bind eligible sources and compare identifiers, numeric values, dimensions, tolerances, counts, timing and quantifiers. Preserve all plausible candidates; no favorable selection. Evidence of one relation is not evidence of two. Fully inspected absence is not the same as no match in a partial read.
5. If using OCR/LLM, request related observations once per bounded region/document when possible; share results across checks only with matching source hash, scope and extractor version. Define call/page/token limits before running. Do not grow calls with the number of detail rows; use at most bounded targeted follow-up when it can resolve a material uncertainty. Missing references, denied access, or no approved endpoint/data-transfer scope are blockers on those calls, not permission to use a different provider or disclose the original.

## 4. Iterate checker and reference independently

Reuse repository-native resources, fact/IR primitives and composition (read, bind, scope, compare, combine). Add a shared operation only if it has genuine reusable semantics. Rules own applicability, scope, quantifiers, exceptions, statuses and remedy. Preserve evidence and assessed ranges in the run record even when the UI shows only a summary.

Change one cause at a time. Validate from the production entry point on at least one independent variant or held-out example. Separate verdict/path, evidence and cost/latency acceptance; no target score. For model-sensitive paths do bounded repeats on identical inputs and report first-pass versus repeats, not a stitched score as one run. Record parameters, fixtures, commands/results and remaining unknowns. Do not silently publish rules, write business answers, change authoritative references, or run external/paid work beyond the authorized scope.

Deliver: a decision summary; auditable findings and business questions; proposed or implemented changes (separately for checker, rules, vocabulary, reference and reporting); validation and limitations. A correct checker may produce more detail than a reference or disagree for a defensible reason.
