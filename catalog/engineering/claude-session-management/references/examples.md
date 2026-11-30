# Examples

Invented conversations. They show how the rules of
[partition.md](../commands/partition.md) and
[rebuild.md](../commands/rebuild.md) decide; they add no rule.

## Boundaries

A session of 14 turns about a small web shop:

```text
 1  human: checkout returns 500 for carts with a coupon
 2  human: here is the log line
 3  human: looks fixed, add a regression test
 4  human: commit and open the PR
 5  human: CI is red on lint, fix it
 6  human: unrelated: can we add CSV export of orders?
 7  human: columns should match the admin table
 8  human: export works, ship it
 9  human: the coupon PR got a review comment about rounding
10  human: (steer, sent while turn 9 was running) also check negative totals
11  human: pushed? good
12  human: now the export times out on 50k orders
13  human: stream it instead of building it in memory
14  human: merged
```

Right:

```text
P001  turn 1   Coupon carts check out without a 500
P002  turn 6   Orders can be exported as CSV
P003  turn 9   Coupon totals round correctly after review
P004  turn 12  CSV export handles 50k orders
```

- Turns 2 to 5 stay in P001: diagnosis, test, commit, and CI repair serve one
  outcome.
- Turn 9 returns to the coupon work. `A → B → A resumed` is three parts, so it
  opens P003 rather than joining P001.
- Turn 12 changes what the export must do and can be resumed on its own. Had
  it been "fix the typo in the header row", it would stay in P002.

Wrong, and why:

| Plan | Fault |
|---|---|
| One part per turn that names a new activity (test, commit, CI) | Activities of one objective are not objectives |
| P001 = turns 1–5 and 9–11 | Parts are contiguous; a resumed objective is a new part |
| A part starting at turn 10 | A steer is never a legal anchor |
| P002 and P004 merged "because both are export" | They have different outcomes and each is resumable alone; a shared topic is not a reason |
| A cut at turn 8 "because P002 was getting long" | Length is never a reason |
| Title `Debugging the checkout` | A title states the outcome, not the activity |

## Carry summaries

For P003 above, which continues the coupon work of P001.

Right:

```text
Checkout failed with a 500 for carts carrying a coupon because the discount
was applied after tax was frozen. The fix moved the discount before the tax
step and added a regression test; it is in an open pull request. CI passed
after a lint fix. A reviewer has asked how discounted totals are rounded;
that question is open. Totals are stored in cents as integers.
```

It says what was reached, what still binds (cents as integers), the state
things were left in (open pull request, CI green), and what remains open.

Wrong, and why:

| Carry | Fault |
|---|---|
| `The user reported a bug, then sent a log, then asked for a test, then…` | Narrates the conversation |
| `Continue by fixing the rounding and reply to the reviewer.` | Instructs the reader |
| `This part answers the review comment about rounding.` | Describes the part itself, which the reader can see |
| `The fix is merged and deployed.` | Not supported by the evidence: the pull request was open |
| A carry on P001 | The first part of a root session continues nothing |
| No carry on P004 "because the export is unrelated to coupons" | Every part after a session's first takes one; here it says the export exists, its columns match the admin table, and it shipped |
