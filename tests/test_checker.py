"""Run with:  python3 -m unittest discover -q"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from groundcheck import CONTRADICTED, NOT_SUPPORTED, PARTIAL, SUPPORTED, check  # noqa: E402
from groundcheck.cases import load_all  # noqa: E402

POLICY = (
    "Customers may return unused items within 30 days of delivery.\n"
    "Approved refunds are issued to the original payment method within 5 business days.\n"
    "Clearance items cannot be returned.\n"
)


def verdicts(reference, answer):
    return [c["verdict"] for c in check(reference, answer)["claims"]]


class TestExampleCases(unittest.TestCase):
    """The three hand-written cases plus the two stretch ones, end to end."""

    def test_every_example_matches_its_expected_verdicts(self):
        cases = load_all()
        self.assertGreaterEqual(len(cases), 3, "expected at least three example cases")
        for case in cases:
            with self.subTest(case=case["name"]):
                got = verdicts(case["reference"], case["answer"])
                self.assertEqual(case["expected"], got)


class TestVerdictRules(unittest.TestCase):
    def test_restated_fact_is_supported(self):
        self.assertEqual(
            [SUPPORTED],
            verdicts(POLICY, "Unused items may be returned within 30 days of delivery."),
        )

    def test_invented_fact_is_not_supported(self):
        self.assertEqual(
            [NOT_SUPPORTED],
            verdicts(POLICY, "A courier will collect the parcel from your doorstep."),
        )

    def test_half_grounded_claim_is_partial(self):
        # "within 30 days" is in the policy; "and a prepaid label" is not.
        self.assertEqual(
            [PARTIAL],
            verdicts(POLICY, "Unused items can be returned within 30 days using a prepaid label."),
        )

    def test_wrong_number_is_a_contradiction_not_a_miss(self):
        self.assertEqual(
            [CONTRADICTED],
            verdicts(POLICY, "Customers may return unused items within 90 days of delivery."),
        )

    def test_flipped_polarity_is_a_contradiction(self):
        self.assertEqual(
            [CONTRADICTED],
            verdicts(POLICY, "Clearance items can be returned."),
        )

    def test_matching_polarity_is_not_a_contradiction(self):
        self.assertEqual([SUPPORTED], verdicts(POLICY, "Clearance items cannot be returned."))

    def test_invented_number_never_counts_as_supported(self):
        report = check(POLICY, "Approved refunds are issued to the original payment method "
                               "within 2 business days.")
        self.assertNotEqual(SUPPORTED, report["claims"][0]["verdict"])


class TestReportShape(unittest.TestCase):
    def test_wholly_ungrounded_answer_is_flagged(self):
        report = check(POLICY, "Open the sign-in page and choose Forgotten password.")
        self.assertTrue(report["ungrounded"])

    def test_grounded_answer_is_not_flagged_as_ungrounded(self):
        report = check(POLICY, "Unused items may be returned within 30 days of delivery.")
        self.assertFalse(report["ungrounded"])

    def test_facts_left_out_of_the_answer_are_listed(self):
        report = check(POLICY, "Unused items may be returned within 30 days of delivery.")
        self.assertTrue(any("5 business days" in o for o in report["omissions"]))

    def test_a_claim_stitched_from_unrelated_rules_is_not_supported(self):
        # Every content word below appears in the policy, spread over three
        # sentences - but the policy says clearance items cannot be returned at
        # all. Raw word overlap scores this 0.88; the checker must still refuse
        # to call it supported.
        report = check(
            POLICY,
            "Clearance items are refunded to the original payment method within 30 days.",
        )
        claim = report["claims"][0]
        self.assertLessEqual(len(claim["evidence"]), 2)
        self.assertEqual(PARTIAL, claim["verdict"])
        self.assertIn("clearanc", claim["reason"])

    def test_known_failure_word_salad_scores_as_supported(self):
        """Pinned on purpose: this is WRONG and NOTES.md explains why.

        Bag-of-words has no notion of which noun is the subject, so a
        scrambled sentence made of the right words scores perfectly. The test
        exists so the bug is visible in CI rather than discovered in use - if
        someone fixes it, this test fails and they update NOTES.md.
        """
        self.assertEqual(
            [SUPPORTED],
            verdicts(POLICY, "Delivery may be returned within 30 days of unused items."),
        )

    def test_known_failure_correct_paraphrase_is_missed(self):
        """Also wrong, also deliberate: 'a month' is 30 days, but no shared
        vocabulary means no score. See NOTES.md, failure 1."""
        self.assertEqual(
            [NOT_SUPPORTED],
            verdicts(POLICY, "You have a month to send the item back."),
        )

    def test_empty_answer_yields_no_claims(self):
        report = check(POLICY, "")
        self.assertEqual([], report["claims"])
        self.assertFalse(report["ungrounded"])


class TestEvaluation(unittest.TestCase):
    """The eval set is part of the deliverable, so it gets guarded too."""

    def setUp(self):
        from groundcheck.evaluate import DOCUMENTS, load_labelled, predict

        self.rows = load_labelled()
        self.gold = [r["gold"] for r in self.rows]
        self.documents = DOCUMENTS
        self._predict = predict

    def test_labelled_set_is_well_formed(self):
        allowed = {SUPPORTED, PARTIAL, NOT_SUPPORTED, CONTRADICTED}
        self.assertGreaterEqual(len(self.rows), 40)
        for row in self.rows:
            self.assertIn(row["gold"], allowed, row["claim"])
            self.assertIn(row["doc"], self.documents, row["claim"])

    def test_checker_beats_both_baselines(self):
        """If the number, polarity and mentioned-elsewhere checks do not beat
        plain word overlap, they are decoration and should be deleted."""
        from groundcheck.checker import Config
        from groundcheck.evaluate import accuracy

        ours = accuracy(self.gold, self._predict(self.rows, Config()))
        overlap_only = accuracy(
            self.gold,
            self._predict(
                self.rows,
                Config(
                    use_number_check=False,
                    use_polarity_check=False,
                    use_elsewhere_check=False,
                ),
            ),
        )
        always_supported = accuracy(self.gold, [SUPPORTED] * len(self.rows))
        self.assertGreater(ours, overlap_only)
        self.assertGreater(ours, always_supported)

    def test_number_swaps_are_caught_reliably(self):
        """The one thing this checker is genuinely good at - keep it that way."""
        from groundcheck.checker import Config
        from groundcheck.evaluate import accuracy

        rows = [r for r in self.rows if r.get("trap") == "number"]
        gold = [r["gold"] for r in rows]
        self.assertEqual(1.0, accuracy(gold, self._predict(rows, Config())))


if __name__ == "__main__":
    unittest.main()
