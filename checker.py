"""Check claims in a support answer against a plain text policy."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Literal

from policy_rules import Fact, parse_fact, question_intents


Verdict = Literal["supported", "contradicted", "unsupported"]
CoverageStatus = Literal["covered", "answered incorrectly", "potentially missing", "unclear"]


@dataclass(frozen=True)
class ClaimResult:
    text: str
    verdict: Verdict
    reason: str
    reference_quote: str | None = None
    conflicting_quote: str | None = None


@dataclass(frozen=True)
class CoverageFinding:
    intent: str
    status: CoverageStatus
    reference_quote: str | None = None


@dataclass(frozen=True)
class Report:
    claims: tuple[ClaimResult, ...]
    coverage: tuple[CoverageFinding, ...] | None


@dataclass(frozen=True)
class _PolicyEntry:
    quote: str
    normalized: str
    words: set[str]
    fact: Fact | None
    qualifier: str | None


LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:[-*•]|\d+[.)])[ \t]+")
SENTENCE_BOUNDARY = re.compile(r"\n[ \t]*\n|(?<=[.!?])\s+")
ABBREVIATION = re.compile(r"\b(?:e\.g\.|i\.e\.|mr\.|mrs\.|ms\.|dr\.)$", re.I)
WORD = re.compile(r"\b(?:\d+(?:\.\d+)?|[^\W\d_]+)\b")
STOP_WORDS = frozenset(
    "a an the i you it we they your our their this that these those "
    "is am are be was were been do does did have has had can will would should "
    "of to for in on at by from with and or as about".split()
)
LINKED_QUALIFIER = re.compile(
    r"^this(?: (?:rule|policy|window|offer|requirement))? "
    r"(?:applies only|only applies|does not apply|excludes)\b"
)
CONFLICT_REASONS = {
    "number": "The claim changes a stated number.",
    "receipt": "The claim reverses the receipt requirement.",
    "refund method": "The claim names a different refund method.",
    "polarity": "The claim reverses a policy statement by adding or removing 'not'.",
}


def _sentences(text: str) -> list[str]:
    # A block boundary preserves unpunctuated bullets and lets prose wrap.
    blocks = LIST_MARKER.sub("\n\n", "\n".join(text.splitlines()))
    sentences = []
    start = 0
    for boundary in SENTENCE_BOUNDARY.finditer(blocks):
        preceding_text = blocks[max(start, boundary.start() - 8):boundary.start()]
        if boundary.group().count("\n") < 2 and ABBREVIATION.search(preceding_text):
            continue
        sentences.append(blocks[start:boundary.start()].strip())
        start = boundary.end()
    sentences.append(blocks[start:].strip())
    return [part for part in sentences if not part.endswith("?") and WORD.search(part)]


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!").rstrip()


def _content_words(normalized: str) -> set[str]:
    return set(WORD.findall(normalized)) - STOP_WORDS


def _with_qualifiers(sentences: list[str]) -> list[tuple[str, str | None]]:
    # A qualifier is attached only when it explicitly refers to the preceding rule.
    following = sentences[1:] + [None]
    return [
        (sentence, next_sentence if next_sentence and LINKED_QUALIFIER.search(_normalize(next_sentence)) else None)
        for sentence, next_sentence in zip(sentences, following)
    ]


def _policy_entries(reference_text: str) -> list[_PolicyEntry]:
    entries = []
    seen = set()
    for quote, qualifier in _with_qualifiers(_sentences(reference_text)):
        normalized = _normalize(quote)
        key = normalized, _normalize(qualifier) if qualifier else None
        if key not in seen:
            entries.append(_PolicyEntry(quote, normalized, _content_words(normalized), parse_fact(normalized), qualifier))
            seen.add(key)
    return entries


def _quote(entry: _PolicyEntry) -> str:
    return f"{entry.quote} {entry.qualifier}" if entry.qualifier else entry.quote


def _closest_entry(claim: str, policy: list[_PolicyEntry]) -> _PolicyEntry | None:
    claim_words = _content_words(claim)
    best_score = (0, 0, 0)
    best = None
    for entry in policy:
        shared = claim_words & entry.words
        # Shared words about the subject matter outrank shared numbers alone.
        score = (sum(word[0].isalpha() for word in shared), len(shared), -len(claim_words | entry.words))
        if score > best_score:
            best_score, best = score, entry
    return best


def _check_claim(claim: str, answer_qualifier: str | None, policy: list[_PolicyEntry]) -> ClaimResult:
    normalized = _normalize(claim)
    if not policy:
        return ClaimResult(claim, "unsupported", "No reference text was supplied.")

    fact = parse_fact(normalized)
    matches, opposing = [], []
    for entry in policy:
        if entry.normalized == normalized or (fact is not None and fact == entry.fact):
            matches.append(entry)
        elif fact and entry.fact and fact.key == entry.fact.key and not entry.qualifier:
            opposing.append(entry)

    eligible = [
        entry for entry in matches
        if not entry.qualifier or (answer_qualifier and _normalize(answer_qualifier) == _normalize(entry.qualifier))
    ]
    if matches and not eligible:
        return ClaimResult(claim, "unsupported", "The answer drops a condition from the policy.", _quote(matches[0]))

    if opposing and any(entry.fact and entry.fact.value != opposing[0].fact.value for entry in opposing[1:]):
        first = opposing[0]
        different = next(entry for entry in opposing[1:] if entry.fact.value != first.fact.value)
        return ClaimResult(claim, "unsupported", "The policy gives conflicting values.", _quote(first), _quote(different))
    if eligible:
        entry = min(eligible, key=lambda candidate: candidate.normalized != normalized)
        if opposing and not entry.qualifier:
            return ClaimResult(claim, "unsupported", "The policy gives conflicting values.", _quote(entry), _quote(opposing[0]))
        reason = "Matches the policy wording." if entry.normalized == normalized else "Matches the policy fact."
        return ClaimResult(claim, "supported", reason, _quote(entry))
    if opposing:
        return ClaimResult(claim, "contradicted", CONFLICT_REASONS[fact.key[0]], _quote(opposing[0]))

    closest = _closest_entry(normalized, policy)
    if closest is not None:
        return ClaimResult(claim, "unsupported", "Related wording only.", _quote(closest))
    return ClaimResult(claim, "unsupported", "Off topic by word overlap.")


def _check_coverage(
    question: str, policy: list[_PolicyEntry], claims: tuple[ClaimResult, ...]
) -> tuple[CoverageFinding, ...]:
    findings = []
    for intent in question_intents(_normalize(question)):
        entries = [entry for entry in policy if entry.fact and entry.fact.intent == intent]
        facts = {entry.fact for entry in entries}
        if len(facts) != 1 or any(entry.qualifier for entry in entries):
            findings.append(CoverageFinding(intent, "unclear"))
            continue
        quotes = {entry.quote for entry in entries}
        verdicts = {claim.verdict for claim in claims if claim.reference_quote in quotes}
        status: CoverageStatus = "potentially missing"
        if "contradicted" in verdicts:
            status = "answered incorrectly"
        elif "supported" in verdicts:
            status = "covered"
        findings.append(CoverageFinding(intent, status, entries[0].quote))
    return tuple(findings)


def check_answer(reference_text: str, answer_text: str, *, question: str | None = None) -> Report:
    """Return a verdict per claim and optionally check coverage of the question."""
    policy = _policy_entries(reference_text)
    claims = tuple(_check_claim(sentence, qualifier, policy) for sentence, qualifier in _with_qualifiers(_sentences(answer_text)))
    coverage = _check_coverage(question, policy, claims) if question is not None else None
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
            label = "Policy evidence"
            if claim.conflicting_quote:
                label = "First policy statement"
            elif claim.verdict == "unsupported":
                label = "Closest policy text"
            print(f"   {label} | {claim.reference_quote}")
        if claim.conflicting_quote:
            print(f"   Conflicting policy statement | {claim.conflicting_quote}")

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
