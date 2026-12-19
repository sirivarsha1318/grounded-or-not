# Where this checker gets it wrong

The checker compares bags of weighted words. It has no model of meaning, so
every failure below follows from that one fact. All of them reproduce against
`examples/returns_policy.md`.

## 1. A correct paraphrase that shares no vocabulary is marked wrong

```
NOT_SUPPORTED  0.16  You have a month to send the item back.
```

The policy says *within 30 days of delivery*. The answer is right. The
checker has no idea that a month is 30 days, or that "send back" is
"return". **This is the failure I would worry about most in production**: it
punishes the assistant for writing like a human instead of quoting policy,
so a team acting on these verdicts would push their assistant toward
copy-paste answers.

## 2. Word salad with the right words is marked supported

```
SUPPORTED      1.00  Delivery may be returned within 30 days of unused items.
```

Nonsense, scored perfectly. Every content word is present in one reference
sentence, and nothing in the checker knows what is the subject of what.
Pinned as a test (`test_known_failure_word_salad_scores_as_supported`) so it
is visible rather than hidden.

## 3. Two sentences can be stitched into support for a claim neither makes

```
SUPPORTED      1.00  Return shipping costs nothing on orders over $50.
   doc: Return shipping is free for orders over $50.
   doc: Damaged items are replaced at no cost and return shipping is free whatever the order value.
```

Here the verdict is right by luck, but look at how it got there: `cost` came
from the damaged-goods rule, which has nothing to do with the question. The
second sentence also dragged in a `no`, which flipped the evidence to
negative and cancelled the polarity check. So stitching can both inflate a
score and silently disable a safeguard.

I capped evidence at two sentences and added a rule that a claim mentioning
something the document covers *elsewhere* can never score better than
`PARTIAL` — which does catch the worst version of this:

```
PARTIAL  Clearance items are refunded to the original payment method within 30 days.
         the cited text never mentions clearanc; the document covers that
         somewhere else, which may be a different rule
```

That claim is flatly contradicted by the policy. `PARTIAL` is better than
`SUPPORTED`, but it is still the wrong answer.

## 4. Quantifiers slip through

```
PARTIAL  0.68  Return shipping is always free.
```

The policy makes it free only over $50, so this is an over-generalisation,
arguably a contradiction. It lands on `PARTIAL` only because `always` happens
to be an unmatched word, not because anything understood the word. Swap in a
quantifier that *is* in the document and the guard disappears.

## 5. Sentence splitting is naive

```
PARTIAL        0.51  Returns are accepted within 30 days, e.g.
NOT_SUPPORTED  0.00  a jacket bought on the 1st can go back by the 31st.
```

`e.g.`, `Inc.`, `No.` and decimals inside prose all split a claim in two. Both
halves then get judged on their own and both look worse than the whole.

## 6. The thresholds are not calibrated

0.75 and 0.40 are numbers I picked by looking at five cases I wrote myself.
They are not validated against anything. On a different document — longer
sentences, a legal register, a different vocabulary size — the IDF weights
shift and so does where the thresholds should sit.

---

# The one thing I would change

**Stop scoring claims against single sentences and start scoring them against
retrieved passages, with entailment rather than overlap.**

Concretely, the next version I would build:

1. Keep the claim splitter and the report shape — those are fine and the CLI
   contract would not change.
2. Replace word overlap with a sentence-embedding model (`all-MiniLM-L6-v2`
   runs locally, no API) to retrieve the top 3 candidate passages. That alone
   fixes failure 1, the paraphrase problem, which is the one that matters.
3. Then run a small local NLI model over (passage, claim) and read the
   verdict off the entailment/contradiction/neutral head. That fixes 2 and 4,
   because NLI models are trained on exactly the word-order and quantifier
   traps that break bag-of-words.
4. Keep the number-clash check. It is cheap, it is deterministic, and NLI
   models are genuinely unreliable on digits.

I would keep the current checker as the fallback for when no model is
available, and — more useful — as the baseline to beat. The honest version of
that step is to build a labelled set of 50 or so cases first, measure this
checker on it, then measure the embedding version against the same set. Right
now I have five cases I wrote myself and no idea what the accuracy is, which
is the real gap in this submission.

# Where I stopped

Roughly an hour, as suggested. Core plus the four stretches. Not done: a
labelled evaluation set, any calibration of the thresholds, and claim
splitting that survives abbreviations.
