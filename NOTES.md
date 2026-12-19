# What it scores, where it fails, what I would change

## It gets 63% right

Measured on 46 hand-labelled claims across two policies
(`python3 -m groundcheck.evaluate`, labelling method in `eval/README.md`):

| | accuracy |
|---|---|
| always say SUPPORTED | 0.46 |
| word overlap alone | 0.52 |
| **this checker** | **0.63** |

So the number, polarity and mentioned-elsewhere checks are worth about 11
points over raw overlap. They earn their place, but not by a landslide, and
63% is not a number I would ship behind.

Per verdict:

| | precision | recall | n |
|---|---|---|---|
| SUPPORTED | 0.82 | 0.67 | 21 |
| PARTIAL | 0.21 | 1.00 | 3 |
| NOT_SUPPORTED | 0.75 | 0.67 | 9 |
| CONTRADICTED | 0.86 | 0.46 | 13 |

Two things jump out, and neither was visible before I measured.

**`PARTIAL` has 0.21 precision.** It catches all three real partials and
drags in twenty claims that belong somewhere else. `PARTIAL` is not a verdict
in this checker, it is where uncertainty goes to hide.

**`CONTRADICTED` has 0.86 precision but 0.46 recall.** When it says the
document disagrees, believe it. When it stays quiet, that means nothing. For
a support team that is the wrong way round — a missed contradiction is the
expensive error, a false alarm merely wastes a minute.

## Accuracy by what makes the claim hard

| trap | accuracy | n |
|---|---|---|
| number swapped | 1.00 | 4 |
| plain restatement | 0.93 | 14 |
| negation | 0.83 | 6 |
| more than one claim in a sentence | 0.75 | 4 |
| document is silent | 0.50 | 6 |
| **paraphrase** | **0.12** | 8 |
| **quantifier creep** | **0.00** | 3 |
| **stitched from two rules** | **0.00** | 1 |

The number check is perfect and the easy cases are easy. Everything that
needs to know what words *mean* collapses.

## The failures, concretely

**1. A correct paraphrase is marked wrong — 0.12 accuracy, the worst row in
the table.**

```
gold SUPPORTED  got NOT_SUPPORTED   You have a month to send the item back.
gold SUPPORTED  got NOT_SUPPORTED   Refunds go to the card you originally paid with.
```

Both are right. The policy says *30 days* and *original payment method*. No
shared vocabulary, no score. This is the failure that matters most in
production: it punishes an assistant for writing like a human instead of
quoting policy, so a team acting on these verdicts would push their
assistant toward copy-paste answers.

**2. Quantifier creep is invisible — 0.00.**

```
gold CONTRADICTED  got PARTIAL  Return shipping is always free.
gold CONTRADICTED  got SUPPORTED  Every leave request must be submitted two weeks in advance.
```

The policies say free *over $50*, and notice required for *3 or more
consecutive days*. `always` and `every` quietly delete a condition. Nothing
in a bag of words can see that, and the second one scores a confident
`SUPPORTED` — the exact failure mode the brief describes.

**3. Word salad scores perfectly.**

```
SUPPORTED  1.00  Delivery may be returned within 30 days of unused items.
```

Nonsense. Every content word is present in one sentence and nothing knows
which noun is the subject. Pinned as a test so it stays visible.

**4. The polarity check misfires on an incidental negative.**

```
gold SUPPORTED  got CONTRADICTED
  For a damaged item, return shipping is free whatever the order was worth.
  doc: Damaged items are replaced at no cost and return shipping is free whatever the order value.
```

The claim is a faithful restatement. The cited sentence happens to contain
*no cost*, the claim does not, so the polarity test reports a flip. The check
compares two whole sentences when what it means to compare is one predicate.

**5. Stitching across rules — 0.00 on its one row.**

```
gold CONTRADICTED  got PARTIAL
  Clearance items are refunded to the original payment method within 30 days.
```

Clearance items cannot be returned at all. The claim's words are drawn from
two unrelated rules. I capped evidence at two sentences and added a rule that
a claim mentioning something the document covers *elsewhere* can never beat
`PARTIAL`, which pulled this off `SUPPORTED` — but `PARTIAL` is still wrong.

**6. Silence is only caught half the time — 0.50.** When the document simply
does not cover a topic, incidental word overlap still lifts the claim into
`PARTIAL`.

**7. Sentence splitting is naive.** `e.g.`, `Inc.` and decimals in prose
split one claim into two, and both halves then score worse than the whole.

**8. The thresholds are not calibrated.** 0.75 and 0.40 were picked by eye.
You can watch them move the verdicts:

```bash
python3 -c "
from groundcheck import check, Config
from groundcheck.cases import load_case
c = load_case('examples/03_in_between.json')
for t in (0.55, 0.75, 0.95):
    print(t, [x['verdict'] for x in check(c['reference'], c['answer'], config=Config(supported_at=t))['claims']])
"
```

Now that there is a labelled set, these should be fitted to it rather than
guessed — I ran out of time before doing that.

---

# The one thing I would change

**Make the checker say "I don't know."**

Before measuring, I would have said "use embeddings" — and that is still the
right second step. But the eval changed my mind about what comes first. A
`PARTIAL` precision of 0.21 says this checker already knows when it is out of
its depth; it just has no way to admit it, so it files that uncertainty under
a verdict and the reader cannot tell a real partial from a shrug.

So: a middle band that returns `UNSURE — needs a human`, tuned on the
labelled set so that the claims it keeps a verdict on are ones it gets right
most of the time. That trades coverage for trustworthiness, which is the
right trade for a support team. A checker that answers 60% of claims at 90%
accuracy is useful. One that answers everything at 63% is not, because you
have to check all of it anyway.

Then, in order:

1. Sentence embeddings (`all-MiniLM-L6-v2`, runs locally, no API) for
   retrieval. That targets the paraphrase row — 0.12 accuracy over 8 claims,
   the single biggest loss on the board.
2. A local NLI model over (passage, claim) read off the
   entailment/contradiction/neutral head, for the quantifier and word-order
   traps that bag-of-words cannot see in principle.
3. Keep the number check exactly as it is. It scores 1.00, it is three lines,
   and NLI models are famously unreliable on digits.

Every one of those is now a measurable claim rather than a hunch, because the
labelled set and the baselines are in the repo. That is the part I would not
give up.

# Where I stopped

Core, four stretches, and the evaluation. Not done: fitting the thresholds to
the labelled set, the `UNSURE` band, a second labeller to check my labels
against, and claim splitting that survives abbreviations. The labelled set is
46 rows written by one person who also wrote the policies, so treat 63% as a
rough reading, not a benchmark.
