"""Check claims in a support answer against a plain text policy."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import re
from typing import Literal


Verdict = Literal["supported", "contradicted", "unsupported"]
CoverageStatus = Literal["covered", "answered incorrectly", "potentially missing", "unclear"]


@dataclass(frozen=True)
class ClaimResult:
    text: str
    verdict: Verdict
    reason: str
    reference_quote: str | None = None


@dataclass(frozen=True)
class CoverageFinding:
    intent: str
    status: CoverageStatus
    reference_quote: str | None = None


@dataclass(frozen=True)
class Report:
    claims: tuple[ClaimResult, ...]
    coverage: tuple[CoverageFinding, ...] | None


LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:[-*•]|\d+[.)])[ \t]+")
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n[ \t]*\n")
WORD = re.compile(r"\b(?:\d+(?:\.\d+)?|[^\W\d_]+)\b")
STOP_WORDS = frozenset(
    "a an the i you it we they your our their this that these those "
    "is am are be was were been do does did have has had can will would should "
    "of to for in on at by from with and or as about".split()
)

COMPLEX_STATEMENT = re.compile(
    r"\b(?:and|or|but|if|unless|except|when|while|until|before|after|"
    r"only|either|neither|although|provided|maybe|typically|usually)\b"
)
TIME_UNIT = r"(?:(?:business|calendar) )?(?:days?|hours?|weeks?|months?|years?)"
NUMBER = r"[0-9]+(?:\.[0-9]+)?"
SCALAR = re.compile(
    rf"(?P<subject>[a-z]+(?:[ -][a-z]+)* (?:is|are)) "
    rf"(?P<currency>[$£€])?(?P<value>{NUMBER})(?P<unit> ?%| {TIME_UNIT})?"
)
POLARITY = re.compile(
    r"(?P<subject>[a-z]+(?:[ -][a-z]+)* (?:is|are)) "
    r"(?P<negation>not )?"
    r"(?P<predicate>(?:required|allowed|eligible|available|permitted|refundable)\b[^,;:!?]*)"
)

RETURN = re.compile(r"\b(?:returns?|returned|returning)\b")
TIMING_CUE = re.compile(
    r"\b(?:deadline|return window)\b|"
    r"\b(?:how long|when|how many days)\b.*\b(?:to return|can (?:i|we|you) return)\b"
)
RECEIPT = re.compile(r"\breceipts?\b")
RECEIPT_CUE = re.compile(r"\b(?:need(?:s|ed)?|requir(?:e|es|ed)|must)\b")
GENERIC_RECEIPT_QUESTION = re.compile(
    r"(?:do (?:i|we|you) (?:still )?need (?:a|the) (?:original )?receipt|"
    r"is (?:a|the) (?:original )?receipt required)"
)
DURATION = re.compile(rf"\b{NUMBER} {TIME_UNIT}\b")
RETURN_TIMING = re.compile(
    r"\breturn (?:window|deadline)\b|\b(?:return|returned|accepted)\b within\b"
)


def _sentences(text: str) -> list[str]:
    # A block boundary preserves unpunctuated bullets and lets prose wrap.
    blocks = LIST_MARKER.sub("\n\n", "\n".join(text.splitlines()))
    sentences = (part.strip() for part in SENTENCE_BOUNDARY.split(blocks))
    return [part for part in sentences if not part.endswith("?") and WORD.search(part)]


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!").rstrip()


def _content_words(normalized: str) -> set[str]:
    return set(WORD.findall(normalized)) - STOP_WORDS


def _conflict_reason(claim: str, reference: str) -> str | None:
    if COMPLEX_STATEMENT.search(claim) or COMPLEX_STATEMENT.search(reference):
        return None

    claim_number = SCALAR.fullmatch(claim)
    reference_number = SCALAR.fullmatch(reference)
    if claim_number and reference_number:
        fields = ("subject", "currency", "unit")
        same_fields = all(claim_number[field] == reference_number[field] for field in fields)
        if same_fields and Decimal(claim_number["value"]) != Decimal(reference_number["value"]):
            return "The claim changes a stated number."

    claim_polarity = POLARITY.fullmatch(claim)
    reference_polarity = POLARITY.fullmatch(reference)
    if claim_polarity and reference_polarity:
        if (
            claim_polarity["subject"] == reference_polarity["subject"]
            and claim_polarity["predicate"] == reference_polarity["predicate"]
            and claim_polarity["negation"] != reference_polarity["negation"]
        ):
            return "The claim reverses a policy statement by adding or removing 'not'."
    return None


def _check_claim(
    claim: str, policy: list[tuple[str, str, set[str]]], exact_quotes: dict[str, str]
) -> ClaimResult:
    normalized = _normalize(claim)
    if normalized in exact_quotes:
        return ClaimResult(claim, "supported", "Matches the policy wording.", exact_quotes[normalized])
    if not policy:
        return ClaimResult(claim, "unsupported", "No reference text was supplied.")

    claim_words = _content_words(normalized)
    closest_quote = None
    best_overlap = 0
    for quote, policy_text, policy_words in policy:
        conflict = _conflict_reason(normalized, policy_text)
        if conflict:
            return ClaimResult(claim, "contradicted", conflict, quote)
        overlap = len(claim_words & policy_words)
        if overlap > best_overlap:
            best_overlap = overlap
            closest_quote = quote

    if closest_quote is not None:
        return ClaimResult(claim, "unsupported", "Related wording only.", closest_quote)
    return ClaimResult(claim, "unsupported", "Off topic by word overlap.")


def _check_coverage(
    question: str, policy: dict[str, str], claims: tuple[ClaimResult, ...]
) -> tuple[CoverageFinding, ...]:
    # Scope intent cues to each part of a question so they do not mix across requests.
    parts = [part.strip() for part in re.split(r"[.!?;]+|\band\b", _normalize(question))]
    candidates: dict[str, list[str]] = {}
    if any(RETURN.search(part) and TIMING_CUE.search(part) for part in parts):
        candidates["return timing"] = [
            quote for sentence, quote in policy.items()
            if RETURN.search(sentence) and RETURN_TIMING.search(sentence) and DURATION.search(sentence)
        ]
    if any(
        (RETURN.search(part) and RECEIPT.search(part) and RECEIPT_CUE.search(part))
        or GENERIC_RECEIPT_QUESTION.fullmatch(part)
        for part in parts
    ):
        candidates["receipt requirement"] = [
            quote for sentence, quote in policy.items()
            if RETURN.search(sentence) and RECEIPT.search(sentence)
            and (RECEIPT_CUE.search(sentence) or "optional" in _content_words(sentence))
        ]

    findings = []
    for intent, quotes in candidates.items():
        if len(quotes) != 1:
            findings.append(CoverageFinding(intent, "unclear"))
            continue
        quote = quotes[0]
        verdicts = {claim.verdict for claim in claims if claim.reference_quote == quote}
        status: CoverageStatus = "potentially missing"
        if "supported" in verdicts:
            status = "covered"
        elif "contradicted" in verdicts:
            status = "answered incorrectly"
        findings.append(CoverageFinding(intent, status, quote))
    return tuple(findings)


def check_answer(reference_text: str, answer_text: str, *, question: str | None = None) -> Report:
    """Return a verdict per claim and optionally check coverage of the question."""
    quotes: dict[str, str] = {}
    for sentence in _sentences(reference_text):
        quotes.setdefault(_normalize(sentence), sentence)
    policy = [(quote, normalized, _content_words(normalized)) for normalized, quote in quotes.items()]
    claims = tuple(_check_claim(sentence, policy, quotes) for sentence in _sentences(answer_text))
    coverage = _check_coverage(question, quotes, claims) if question is not None else None
    return Report(claims, coverage)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path, help="UTF-8 policy file")
    parser.add_argument("--answer", required=True, type=Path, help="UTF-8 answer file")
    parser.add_argument("--question", help="Customer question for the optional coverage check")
    args = parser.parse_args()

    texts = []
    for label, path in (("reference", args.reference), ("answer", args.answer)):
        try:
            texts.append(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError) as error:
            parser.error(f"Could not read {label} file {path} ({error})")

    reference_text, answer_text = texts
    report = check_answer(reference_text, answer_text, question=args.question)
    if not report.claims:
        print("No claims found in the answer.")
    for number, claim in enumerate(report.claims, start=1):
        print(f"{number}. [{claim.verdict.upper()}] {claim.text}")
        print(f"   {claim.reason}")
        if claim.reference_quote is not None:
            label = "Closest policy text" if claim.verdict == "unsupported" else "Policy evidence"
            print(f"   {label} | {claim.reference_quote}")

    if report.coverage is not None:
        print("\nQuestion coverage")
        if not report.coverage:
            print("No specific required facts inferred.")
        for finding in report.coverage:
            print(f"- [{finding.status.upper()}] {finding.intent}")
            if finding.reference_quote is not None:
                print(f"  Required policy fact | {finding.reference_quote}")
            else:
                print("  The policy has no single clear match for this part of the question.")


if __name__ == "__main__":
    main()
