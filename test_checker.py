from pathlib import Path
import subprocess
import sys
import unittest

from checker import check_answer


ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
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
            ("duplicate rule", reference + "\nTHE RETURN WINDOW IS 30 DAYS!", WINDOW,
             "How long do I have to return it?", [("return timing", "covered", WINDOW)]),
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

    def test_contradictions_require_matching_context(self):
        cases = (
            ("decimal fee", "The service fee is $5.50.", "The service fee is $7.25.", "contradicted"),
            ("removed negation", "A receipt is not required for returns.",
             "A receipt is required for returns.", "contradicted"),
            ("changed currency", "The service fee is $5.", "The service fee is £7.", "unsupported"),
            ("changed unit", WINDOW, "The return window is 4 weeks.", "unsupported"),
            ("different policy fact", WINDOW, "The warranty window is 60 days.", "unsupported"),
            ("condition", "A receipt is required for returns if the item is opened.",
             "A receipt is not required for returns if the item is opened.", "unsupported"),
        )
        for name, reference, answer, expected in cases:
            with self.subTest(case=name):
                claim, = check_answer(reference, answer).claims
                self.assertEqual(claim.verdict, expected)
                self.assertEqual(claim.reference_quote, reference)

    def test_cli_report_and_missing_file_error(self):
        command = [sys.executable, "checker.py", "--answer", "examples/mixed.txt", "--reference"]
        result = subprocess.run(
            [*command, "examples/policy.txt", "--question", QUESTION],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("1. [SUPPORTED] The return window is 30 days.", result.stdout)
        self.assertIn("2. [UNSUPPORTED] Returns include a prepaid shipping label.", result.stdout)
        self.assertIn("[POTENTIALLY MISSING] receipt requirement", result.stdout)

        result = subprocess.run(
            [*command, "examples/does-not-exist.txt"],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Could not read reference file", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
