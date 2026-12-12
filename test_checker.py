from pathlib import Path
import unittest

from checker import check_answer


EXAMPLES = Path(__file__).parent / "examples"
WINDOW = "The return window is 30 days."
RECEIPT = "A receipt is required for returns."
QUESTION = "How long do I have to return it, and do I need a receipt?"


class CheckerTests(unittest.TestCase):
    def test_claim_verdicts(self):
        reference = (EXAMPLES / "policy.txt").read_text(encoding="utf-8")
        example_cases = (
            ("supported", [(RECEIPT, "supported", RECEIPT)]),
            ("unsupported", [("Returns include a prepaid shipping label.", "unsupported", RECEIPT)]),
            ("mixed", [
                (WINDOW, "supported", WINDOW),
                ("Returns include a prepaid shipping label.", "unsupported", RECEIPT),
            ]),
            ("contradiction", [("The return window is 60 days.", "contradicted", WINDOW)]),
            ("off_topic", [("The moon orbits Earth.", "unsupported", None)]),
        )
        for name, expected in example_cases:
            with self.subTest(example=name):
                answer = (EXAMPLES / f"{name}.txt").read_text(encoding="utf-8")
                report = check_answer(reference, answer)
                self.assertEqual(
                    [(claim.text, claim.verdict, claim.reference_quote) for claim in report.claims],
                    expected,
                )
                self.assertIsNone(report.coverage)

        edge_cases = (
            ("negation", reference, "A receipt is not required for returns.", "contradicted", RECEIPT),
            ("missing reference", " \n", WINDOW, "unsupported", None),
            ("case and bullet", reference, "1. THE RETURN WINDOW IS 30 DAYS!", "supported", WINDOW),
            ("paraphrase", reference, "You have 30 days to send it back.", "unsupported", WINDOW),
            ("range", "The fee is $5 or more.", "The fee is $10 or more.",
             "unsupported", "The fee is $5 or more."),
            ("wrapped condition", "Returns are accepted\nonly for unopened items.",
             "Returns are accepted.", "unsupported", "Returns are accepted\nonly for unopened items."),
        )
        for name, policy, answer, verdict, evidence in edge_cases:
            with self.subTest(edge_case=name):
                claim, = check_answer(policy, answer).claims
                self.assertEqual((claim.verdict, claim.reference_quote), (verdict, evidence))

        self.assertEqual(check_answer(reference, "  \n").claims, ())
        self.assertEqual(check_answer(reference, "Do I need a receipt?").claims, ())
        self.assertIn("Off topic", check_answer(reference, "The moon orbits Earth.").claims[0].reason)

    def test_question_coverage(self):
        reference = (EXAMPLES / "policy.txt").read_text(encoding="utf-8")
        cases = (
            ("one omission", reference, WINDOW, QUESTION, [
                ("return timing", "covered", WINDOW),
                ("receipt requirement", "potentially missing", RECEIPT),
            ]),
            ("both covered", reference, reference, QUESTION, [
                ("return timing", "covered", WINDOW),
                ("receipt requirement", "covered", RECEIPT),
            ]),
            ("wrong number", reference, "The return window is 60 days.",
             "How long do I have to return it?", [("return timing", "answered incorrectly", WINDOW)]),
            ("broad question", reference, WINDOW, "What is your return policy?", []),
            ("unrelated question", reference, WINDOW, "How long is the warranty?", []),
            ("unrelated receipt", reference, WINDOW, "Do I need a receipt for warranty service?", []),
            ("return processing", reference, WINDOW, "When will my return be processed?", []),
            ("ambiguous window", reference + "\nThe return window is 60 days.", WINDOW,
             "How long do I have to return it?", [("return timing", "unclear", None)]),
            ("no receipt fact", WINDOW, WINDOW, "Do I need a receipt?",
             [("receipt requirement", "unclear", None)]),
        )
        for name, policy, answer, question, expected in cases:
            with self.subTest(case=name):
                coverage = check_answer(policy, answer, question=question).coverage
                self.assertEqual(
                    [(finding.intent, finding.status, finding.reference_quote) for finding in coverage],
                    expected,
                )


if __name__ == "__main__":
    unittest.main()
