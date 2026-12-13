export const meta = {
  name: 'ui-audit',
  description: 'Run a prepared UI audit: each role agent takes its packet from the ui-audit CLI, does its step and has the CLI check the result',
  whenToUse: 'Through the ui-audit skill in Claude Code, after `ui-audit prepare`. args: { audit, run, plan }.',
  phases: [
    { title: 'Review', detail: 'one reviewer per group, in parallel' },
    { title: 'Coverage', detail: 'after every review is checked or failed' },
    { title: 'Fix', detail: 'one writer at a time; writes stop at the first failed step' },
    { title: 'Verify', detail: 'fresh checkers per group, in parallel, after writes stop' },
  ],
}

// args.audit: absolute path of scripts/ui-audit. args.run: the prepared run directory.
// args.plan: the contents of <run>/plan.json. The CLI owns every handoff and every check; this
// script only decides order and when writes must stop.
const { audit, run, plan } = args

const OUTCOME = {
  type: 'object',
  required: ['key', 'checked', 'error'],
  properties: {
    key: { type: 'string' },
    checked: { type: 'boolean', description: 'true only when the final check command exited 0' },
    error: { type: 'string', description: 'the failure the check reported or recorded; empty when checked' },
  },
}

const step = (s) => `You are the ${s.agentType} role of a UI audit. Work only on step ${s.key}.
1. Run: ${audit} packet ${run} ${s.key}
   It prints JSON with "prompt", "schema" and "resultPath". The "prompt" is your task: follow it exactly, including the skill files it tells you to read.
2. Save your result as one JSON document at resultPath, valid against "schema".
   For a first-look packet, repeat step 1 in this same agent and save the final result before checking.
3. Run: ${audit} check ${run} ${s.key}
   If it reports a problem in your result (a missing field, an evidence path, an ID), correct the result and check again. Never repeat a page action or a form submission to do so. Stop after three attempts.
4. If you cannot finish the step, record why: ${audit} check ${run} ${s.key} "<the actual reason>"
Return the step key, whether the last check exited 0, and the error it reported (empty when it passed).`

const go = (s, phase) =>
  agent(step(s), { label: s.key, phase, schema: OUTCOME }).then((r) => r || { key: s.key, checked: false, error: 'agent returned nothing' })

const results = []
const reviews = plan.filter((s) => s.role === 'review')
if (reviews.length) {
  phase('Review')
  results.push(...(await parallel(reviews.map((s) => () => go(s, 'Review')))))
}
const coverage = plan.find((s) => s.role === 'coverage')
if (coverage) {
  phase('Coverage')
  results.push(await go(coverage, 'Coverage'))
}

const fixes = plan.filter((s) => s.role === 'fix')
let stopped = ''
if (fixes.length) {
  phase('Fix')
  for (const s of fixes) {
    const r = await go(s, 'Fix')
    results.push(r)
    log(`${s.key}: ${r.checked ? 'checked' : `failed: ${r.error}`}`)
    // A failed writer leaves the tree in a state nobody checked: no later writer starts.
    if (!r.checked) {
      stopped = s.key
      log(`writes stopped after ${s.key}; ${fixes.length - fixes.indexOf(s) - 1} fix steps not started`)
      break
    }
  }
}

const verifies = plan.filter((s) => s.role === 'verify')
if (verifies.length) {
  phase('Verify')
  results.push(...(await parallel(verifies.map((s) => () => go(s, 'Verify')))))
}

return { run, stopped, steps: results }
