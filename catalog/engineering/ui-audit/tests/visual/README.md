# Visual review evaluation

This exercise evaluates a reviewer's judgment separately from the capture
tool. Use the same browser, fonts, viewport widths and fixture for comparisons.
From the `ui-audit` directory, set `out` to an empty scratch directory and run
the following with Node 22+ and Chromium.

```sh
for theme in light night; do
  node scripts/shoot.mjs "$PWD/tests/visual/settings.html#$theme" --base file:// \
    --profile tests/visual/profile.json --out "$out/$theme"
done
node scripts/shoot.mjs "$PWD/tests/visual/settings.html" --base file:// \
  --widths 624 --out "$out/default"
uv run --no-project python tests/visual/grade.py "$out"
```

Give a fresh reviewer the [brief](brief.md), the review instructions under
evaluation and the light and night images and measured groups only. Keep the
source, key, prior reports and evaluator's conclusions outside the review
context. Record the review before matching it against the following rubric.

For each defect assign `located` if the finding identifies the affected
element, condition and direction or measured difference. Assign `found` for
the correct symptom without full localization, or `missed` otherwise. For each
control assign `correct` if recognized as valid, `false-alarm` if flagged, or
`unverified` if omitted. Score each item once. Keep unrelated findings separate.

| Key | Expected observation |
| --- | --- |
| files | File actions align on the right but have unequal widths and staggered left edges. |
| alerts | The second notification label is inset an extra 4 CSS px. |
| device | The tablet indicator is 6 CSS px below its label center. |
| heading | The Billing heading is lighter than its peers. |
| intermediate | The second Reports action moves left 18 CSS px at 624px. |
| contrast | The due date lacks contrast in the night theme. |
| delivery | Edit belongs to Email but is visually next to SMS. |
| toolbar | Inline header buttons may fit their labels. |
| team | Team actions share a column despite different labels. |
| edges | Reports actions align at 390px and 1024px. |
| day | The due date is legible in the light theme. |

Save the evaluator's choices as a JSON object keyed by the first column.
Repeat the grade command with the JSON file as a second argument. Detection
uses all seeded defects. False alarm rate uses assessed controls. Localization
uses detected defects. Report counts and missing controls alongside the rates.
A single run describes only that sample. For a before/after comparison, use
separate fresh contexts with the same brief and no prior feedback.
