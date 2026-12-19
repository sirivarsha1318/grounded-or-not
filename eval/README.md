# The labelled set

46 claims over two policies: `../examples/returns_policy.md` and
`leave_policy.md`. Run it with:

```bash
python3 -m groundcheck.evaluate
```

## How the labels were made

By reading the policy and deciding what a careful human reader would say —
**not** by running the checker and writing down its output. If you label from
the output you have measured nothing.

The rules I labelled by:

| Label | When |
|---|---|
| `SUPPORTED` | the document states this, in any wording |
| `PARTIAL` | one part is stated, another part is not |
| `NOT_SUPPORTED` | the document is silent — it neither says this nor denies it |
| `CONTRADICTED` | the document says otherwise |

The line that needed the most care is `NOT_SUPPORTED` vs `CONTRADICTED`.
Silence is not denial. *"Leave requests go through the HR portal"* is
`NOT_SUPPORTED` — the policy says nothing about how requests are submitted.
*"Up to 10 days carry over"* is `CONTRADICTED` — the policy says 5.

The harder judgement is an over-generalised permission. The returns policy
allows **unused** items back within 30 days. Is *"used items can be returned
within 30 days"* contradicted, or merely unstated? I labelled it
`CONTRADICTED`, on the grounds that stretching a permission past its stated
scope denies the scope. Seven rows where the call was arguable carry a `why`
field giving the reasoning, so you can disagree with a specific label rather
than with the set as a whole.

## The `trap` field

Each row is tagged with what makes it hard, so the report can break accuracy
down by failure type rather than giving one number:

- `plain` — straightforward restatement
- `paraphrase` — correct, but worded with different vocabulary
- `number` — a figure swapped for another
- `negation` — polarity matters
- `quantifier` — *always*, *every*, *all* stretching a conditional rule
- `stitch` — true words drawn from two unrelated rules
- `silence` — the document simply does not cover it
- `mixed` — more than one claim in a sentence

## Honest limits of this set

- **46 rows is small.** Each one is worth about 2 percentage points, so
  differences under ~5 points are noise.
- **I wrote both the policies and the claims**, so the vocabulary is mine and
  probably easier than real support traffic.
- **One labeller, no second opinion.** On a real project you would want two
  people labelling independently and a measure of how often they agree.
