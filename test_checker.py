from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from checker import check_answer


ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
WINDOW = "The return window is 30 days."
PARAPHRASED_WINDOW = "You have thirty days to return your item."
RECEIPT = "A receipt is required for returns."
QUESTION = "How long do I have to return it, and do I need a receipt?"


class CheckerTests(unittest.TestCase):
    def test_claim_verdicts(self):
        reference = (EXAMPLES / "policy.txt").read_text(encoding="utf-8")
        example_cases = (
            ("supported", [(RECEIPT, "supported", RECEIPT)]),
            ("unsupported", [("Returns include a prepaid shipping label.", "unsupported", RECEIPT)]),
            ("mixed", [
                (PARAPHRASED_WINDOW, "supported", WINDOW),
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
        self.assertIn(f"1. [SUPPORTED] {PARAPHRASED_WINDOW}", result.stdout)
        self.assertIn("2. [UNSUPPORTED] Returns include a prepaid shipping label.", result.stdout)
        self.assertIn("[POTENTIALLY MISSING] receipt requirement", result.stdout)

        result = subprocess.run(
            [*command, "examples/does-not-exist.txt"],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Could not read reference file", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_equivalent_values_and_phrasing(self):
        cases = (
            (WINDOW, PARAPHRASED_WINDOW),
            ("The return window is 21 days.", "You have twenty-one days to return it."),
            ("The return window is 30 days after delivery.", "You have thirty days after delivery to return it."),
            ("The return window is 30 days after delivery.", "You have thirty days to return it after delivery."),
            ("The service fee is $1,250.50.", "The service fee is $ 1250.5."),
            ("The discount is 10%.", "The discount is ten percent."),
            ("The return window is 1 day.", "The return window is 1.0 days."),
            (RECEIPT, "You must have a receipt to return an item."),
            ("A receipt is optional for returns.", "You don't need a receipt to return an item."),
            ("Refills are not allowed.", "Refills aren’t allowed."),
            ("The refund method is the original payment method.", "The refund method is original payment method."),
        )
        for reference, answer in cases:
            with self.subTest(reference=reference, answer=answer):
                claim, = check_answer(reference, answer).claims
                self.assertEqual((claim.verdict, claim.reference_quote), ("supported", reference))

    def test_structured_conflicts_and_scope(self):
        cases = (
            (WINDOW, "You have ninety days to return your item.", "contradicted"),
            ("The return window is 30 days after delivery.",
             "You have sixty days to return it after delivery.", "contradicted"),
            ("The return window is 30 days after delivery.",
             "You have sixty days to return it after purchase.", "unsupported"),
            ("The return window is 30 days after delivery.", PARAPHRASED_WINDOW, "unsupported"),
            ("Refunds are processed within 5 business days.",
             "Refunds are processed within seven business days.", "contradicted"),
            ("Refunds are processed within 5 business days.",
             "Refunds are processed within seven calendar days.", "unsupported"),
            ("The restocking fee is $2,500.", "The restocking fee is $250.", "contradicted"),
            ("The discount is 10%.", "The discount is twenty percent.", "contradicted"),
            ("The refund method is store credit.", "The refund method is cash.", "contradicted"),
            (RECEIPT, "You don’t need a receipt to return it.", "contradicted"),
            (RECEIPT, "A digital receipt is required for returns.", "unsupported"),
            ("Refills are allowed.", "Refills aren’t allowed.", "contradicted"),
            ("The restocking fee is up to $5.", "The restocking fee is $5.", "unsupported"),
            ("The return window is 30 days for unopened items.", WINDOW, "unsupported"),
            ("The return window is 30 days after delivery.",
             "You have thirty days after delivery to return it after purchase.", "unsupported"),
        )
        for reference, answer, verdict in cases:
            with self.subTest(reference=reference, answer=answer):
                claim, = check_answer(reference, answer).claims
                self.assertEqual((claim.verdict, claim.reference_quote), (verdict, reference))

    def test_qualifiers_and_inconsistent_policy(self):
        condition = "This rule applies only to unopened items."
        reference = f"{WINDOW} {condition}"
        question = "How long do I have to return it?"
        report = check_answer(reference, PARAPHRASED_WINDOW, question=question)
        claim, = report.claims
        self.assertEqual((claim.verdict, claim.reference_quote), ("unsupported", reference))
        self.assertIn("drops a condition", claim.reason)
        self.assertEqual(report.coverage[0].status, "unclear")

        report = check_answer(reference, f"{PARAPHRASED_WINDOW} {condition}")
        self.assertEqual([claim.verdict for claim in report.claims], ["supported", "supported"])
        self.assertEqual(report.claims[0].reference_quote, reference)

        alternate = "The return window is 60 days."
        for answer in (WINDOW, PARAPHRASED_WINDOW, "The return window is 90 days."):
            with self.subTest(answer=answer):
                claim, = check_answer(f"{WINDOW} {alternate}", answer).claims
                self.assertEqual(claim.verdict, "unsupported")
                self.assertIn("conflicting values", claim.reason)
                self.assertEqual({claim.reference_quote, claim.conflicting_quote}, {WINDOW, alternate})

    def test_additional_question_intents(self):
        fee = "The restocking fee is $5."
        refund_time = "Refunds are processed within five business days."
        method = "The refund method is the original payment method."
        reference = f"{WINDOW} {fee} {refund_time} {method}"
        cases = (
            ("Is there a fee for returning an item?", "The restocking fee is $5.00.",
             [("return fee", "covered", fee)]),
            ("When will I get my refund and how will I receive my refund?", WINDOW,
             [("refund timing", "potentially missing", refund_time), ("refund method", "potentially missing", method)]),
            ("How many days until I get a refund?", "Refunds are processed within seven business days.",
             [("refund timing", "answered incorrectly", refund_time)]),
            ("Is my refund issued as store credit?", "The refund method is store credit.",
             [("refund method", "answered incorrectly", method)]),
            ("What is the refund policy?", "", []),
        )
        for question, answer, expected in cases:
            with self.subTest(question=question):
                report = check_answer(reference, answer, question=question)
                self.assertEqual([(item.intent, item.status, item.reference_quote) for item in report.coverage], expected)

    def test_splitting_and_evidence_ranking(self):
        sentence = "A receipt can be printed, e.g. from your order history."
        report = check_answer(f"{sentence} {WINDOW}", f"1. {sentence}\n* {WINDOW}\n2) Is that clear?")
        self.assertEqual([claim.text for claim in report.claims], [sentence, WINDOW])
        self.assertTrue(all(claim.verdict == "supported" for claim in report.claims))

        policy = "Storage lasts 10 days. Refund processing requires approval. Refund processing requires review."
        claim, = check_answer(policy, "Refund processing takes 10 days.").claims
        self.assertEqual(claim.reference_quote, "Refund processing requires approval.")

    def test_cli_handles_bom_and_rejects_invalid_encoding(self):
        with TemporaryDirectory() as folder:
            policy = Path(folder) / "policy.txt"
            policy.write_text(WINDOW, encoding="utf-8-sig")
            command = [sys.executable, "checker.py", "--reference", str(policy), "--answer", "examples/mixed.txt"]
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"1. [SUPPORTED] {PARAPHRASED_WINDOW}", result.stdout)
            policy.write_bytes(b"\xff\xff")
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Could not read reference file", result.stderr)


if __name__ == "__main__":
    unittest.main()
