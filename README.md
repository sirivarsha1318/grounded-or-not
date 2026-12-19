# grounded-or-not

A small checker that takes a reference document and an AI answer, and says
which parts of the answer the document supports.

No API keys, no network, no dependencies — Python 3.9+ and the standard
library only.

**It gets 63% of claims right**, measured on 46 hand-labelled claims across
two policies, against 46% for "always say supported" and 52% for word
overlap alone. The per-verdict breakdown, the eight ways it fails and what I
would change are in [NOTES.md](NOTES.md). Reproduce with
`python3 -m groundcheck.evaluate`.

## Run it

```bash
python3 -m groundcheck
```

That runs every case in `examples/` and prints a verdict per claim. Sample
output:

```
[ok]  SUPPORTED      Unused items can be returned within 30 days of delivery.
        score 0.85 - every substantive word is covered by the cited text
        doc: Customers may return unused items within 30 days of delivery.

[~]   PARTIAL        Return shipping is always free.
        score 0.68 - part of the claim is covered, the rest is not in the document
        doc: Return shipping is free for orders over $50.

[x]   NOT_SUPPORTED  We will text you a tracking link as soon as the parcel is collected.
        score 0.00 - no part of the document overlaps this claim

summary: 2 supported, 1 partial, 1 not_supported
```

On your own files:

```bash
python3 -m groundcheck --reference policy.txt --answer reply.txt
python3 -m groundcheck --case examples/03_in_between.json
python3 -m groundcheck --json          # same thing, machine-readable
```

## Measure it

```bash
python3 -m groundcheck.evaluate
```

Scores the checker against `eval/labelled.jsonl` — 46 claims labelled by
reading the policy, not by running the checker — and prints a confusion
matrix, precision and recall per verdict, accuracy broken down by what makes
each claim hard, a comparison against two baselines, and every claim it got
wrong. How the labels were made, including the arguable ones, is in
[eval/README.md](eval/README.md).

The headline: 0.63 overall. Perfect on swapped numbers, 0.93 on plain
restatements, and 0.12 on correct paraphrases worded differently — which is
the failure worth caring about.

## Tests

```bash
python3 -m unittest discover -q
```

18 tests: the five example cases end to end, the individual verdict rules,
two pinned known-wrong behaviours (so the bugs stay visible rather than
being rediscovered in use), and three guards on the eval set — including one
that fails if the number, polarity and mentioned-elsewhere checks ever stop
beating plain word overlap.

## As a library

```python
from groundcheck import check, render

report = check(reference_text, answer_text)
print(render(report))

report["claims"]      # [{"claim", "verdict", "score", "reason", "evidence"}, ...]
report["summary"]     # {"SUPPORTED": 2, "PARTIAL": 1, ...}
report["ungrounded"]  # True when no claim is grounded at all
report["omissions"]   # obligations in the document the answer skipped
```

## Verdicts

| Verdict | Meaning |
|---|---|
| `SUPPORTED` | the cited text states this |
| `PARTIAL` | part of it is in the document, the rest is not |
| `NOT_SUPPORTED` | the document does not say this |
| `CONTRADICTED` | the document says the opposite, or a different number |

## How it works

1. Split the answer into claims (roughly, sentences) and the reference into
   sentences.
2. Weight words by how rare they are in the reference — a tiny IDF — so
   `clearance` counts for more than `item`. Words the document never uses get
   a high weight; unseen *numbers* get a higher one still, because an invented
   figure is the loudest hallucination signal there is.
3. For each claim, find the reference sentence that covers the most of its
   weighted content. One more sentence may be stitched on if it genuinely
   adds coverage — capped at two, or a claim can be "supported" by assembling
   words from all over the document.
4. Turn coverage into a verdict on two thresholds (0.75 / 0.40).
5. Override that with two checks coverage alone gets backwards:
   - **number clash** — the claim says `60 days`, the cited text says
     `30 days` → `CONTRADICTED`, not `PARTIAL`.
   - **polarity flip** — the claim affirms what the cited text denies →
     `CONTRADICTED`.
   And one that stops a particular false positive: if the claim mentions
   something the document covers *somewhere else* than the text it matched,
   it is capped at `PARTIAL`.

Everything is deterministic: same inputs, same verdicts, no sampling.

### Stretches included

- `report["omissions"]` — obligations and figures in the document (`must`,
  `only`, `within`, anything with a number) that the answer did not mention.
- `CONTRADICTED` as a verdict of its own (`examples/04_contradicts.json`).
- `report["ungrounded"]` — a flag for an answer where nothing lands
  (`examples/05_off_topic.json`).
- `NOTES.md` — where it gets it wrong, with measurements rather than guesses.
- `eval/` — a labelled set, two baselines and an ablation, so every claim in
  `NOTES.md` is checkable.

## Layout

```
groundcheck/checker.py   the whole checker, ~320 lines with comments
groundcheck/__main__.py  CLI
groundcheck/cases.py     loads the JSON case files
groundcheck/evaluate.py  scores the checker against the labelled set
examples/                returns_policy.md + five cases
eval/                    46 labelled claims, a second policy, labelling notes
tests/test_checker.py    unittest
NOTES.md                 the numbers, the failures, and what I would change
```

## Adding a case

```json
{
  "name": "06 - my case",
  "reference_file": "returns_policy.md",
  "answer": "...",
  "expected": ["SUPPORTED", "NOT_SUPPORTED"]
}
```

Drop it in `examples/`. `python3 -m groundcheck` runs it, and the test suite
asserts the verdicts match `expected`.
