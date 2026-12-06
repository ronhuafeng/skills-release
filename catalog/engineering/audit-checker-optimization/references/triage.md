# Triage feedback, disagreements and policy questions

## Working record

Use the smallest record that makes the decision reproducible. It can be a table or the project's existing artifact:

| Field | Record |
|---|---|
| Case identity | Batch, original hash/role, related originals, criterion and rule version |
| Claim | Who said what, precise scope, verdict and reason if any |
| Evidence | File/section/page/cell/region, quoted value, method, inspected range and gaps |
| Divergence | First failing stage, supported consequence and confidence |
| Disposition | Adopt as new evidence; already covered; incorrect; not comparable; pending evidence or policy |
| Next decision | Smallest fix or question; scope, owner and what proves it is done |

Use source-backed severity and decision impact; do not mark material disagreement just because two explanations use different wording. A shared verdict with different supplier remediation is material. A verified observation can be worth keeping without accepting the accompanying inference; credit only the observation the source actually made. Do not present a counterexample discovered in your own review as a contribution by the person whose claim it refutes.

## Ask in the right order

1. **Resolve identity, version and scope first.** Get the exact file and run, not a screenshot of a label. Check if the target never entered audit, if a compared file is out of scope, or if a rule was already superseded. Respect the source's permission and sensitivity.
2. **Try a bounded evidence query.** Inspect only plausible original regions. Ask an extractor for values with roles (not free number picking), locations and literal snippets. Allow an empty or conflicting answer. When the input is complete enough to disprove a match, record the reason rather than calling a model to override it.
3. **Check existing approved interpretations and open questions.** Read the exact decision, authority and scope. An internal draft or model recommendation is not a business answer. The same clause ID is not enough to link a case: match the triggering facts and possible outcomes. An example that yields the same result under both readings does not answer the question.
4. **Ask the owner only if observable facts cannot settle a material policy decision.** Do not stop independent work. Use the team's existing review/card channel where authorized; otherwise draft the question for the requester. Do not contact a business owner, write an answer or publish a change solely because the skill is invoked.

## Business question template

- **Scope:** criterion and revision, cited clause and the sentence that leaves two readings.
- **Case:** one short verified or clearly synthetic example; vary only the unresolved fact, with remaining preconditions met. Include exact original locations only when needed and permitted.
- **Choices:** each reading, resulting verdict or corrective action, and why the clause permits that reading. Include the smallest effect on other scopes or established behavior.
- **Recommendation:** your preferred reading and reason, distinctly marked as a proposal. Ask the owner to choose or give a different reading. Record their actual answer, authority, date and effective scope before applying it.

Examples: two valid lists for the same item give conflicting categories (which list has authority?); a report explicitly describes two measurements (does one study count for both targets, and does it also satisfy a separately required number of studies?); two rows share cause and controls but lead to different harms (does the consistency constraint include the harm?). Do not ask policy questions about mere reader omissions, a proven wrong source, or cases already decided by the applicable text.

## Update the owning layer

- **Originals / batch:** preserve original bytes; correct metadata only from verified source and authorized change.
- **Vocabulary:** add a scoped, approved entry with positive and negative examples. Never infer a global alias from one customer or one clause. Keep unapproved proposals outside executable vocabulary.
- **Rules:** record the approved reading at its owning version; verify precedence, effective scope and compatibility. Do not use an implementation patch as a hidden policy change.
- **Checker:** fix the first failed stage and verify dependent outputs.
- **Reference:** independently re-evaluate the exact original under pinned rules. Retain provenance; track whether the verdict changed, only the reasons changed, or the previous claim was unverified.
- **Report/export:** if the raw run already contains the evidence, fix its propagation or presentation; do not rerun a paid audit merely to rediscover it.
