# Support Policy Check

This checker compares an AI support answer with a policy document. It prints a verdict for each claim and shows the policy sentence that informed it. An optional customer question lets it flag potentially missing facts. The example policy is fictional.

## Demo

The first run recognizes “thirty days” as the documented return window, flags an invented shipping label, and surfaces a missing receipt requirement. The second catches a change from 30 to 60 days.

![Terminal demo showing a supported claim, an invented shipping label, a missing receipt requirement, and a contradicted return window](demo.gif)

## Run it

From the repository root with Python 3.11 or newer:

```sh
python checker.py --reference examples/policy.txt --answer examples/mixed.txt --question "How long do I have to return it, and do I need a receipt?"
```

The example output shows one supported claim, one unsupported claim, and a potentially missing receipt requirement.

```text
1. [SUPPORTED] You have thirty days to return your item.
   Matches the policy fact.
   Policy evidence | The return window is 30 days.
2. [UNSUPPORTED] Returns include a prepaid shipping label.
   Related wording only.
   Closest policy text | A receipt is required for returns.

Question coverage
- [COVERED] return timing
  Required policy fact | The return window is 30 days.
- [POTENTIALLY MISSING] receipt requirement
  Required policy fact | A receipt is required for returns.
```

To check other inputs, pass two UTF-8 text files and optionally a quoted question. The command exits with status `0` when it produces a report. Input errors use exit status `2`. In Python, call `check_answer(reference_text, answer_text, question=...)` from `checker` and read `report.claims` and `report.coverage`.

| Answer file under `examples/` | Expected result |
| --- | --- |
| `supported.txt` | The receipt claim is supported. |
| `unsupported.txt` | The policy mentions returns but gives no evidence of a prepaid label. |
| `mixed.txt` | A paraphrase of the return window is supported. The prepaid label claim is unsupported. |
| `contradiction.txt` | The claim changes the return window from 30 to 60 days. |
| `off_topic.txt` | The claim is unsupported and shares no content words with the policy. |

Run the ten test groups with `python -m unittest -v`. They cover all five fixtures, equivalent and changed values, scope, evidence ranking, omissions, and CLI output and file errors.

## How it decides

| Check | What it recognizes |
| --- | --- |
| Claim boundaries | Sentences and bullets, with guards for decimals and common abbreviations such as `e.g.` |
| Matching wording | Case, whitespace, and ending periods or exclamation marks |
| Matching facts | Number words from zero through ninety-nine, decimal and comma formatting, a few return and receipt paraphrases, and common negative contractions |
| Direct conflicts | Changed amounts or time windows, reversed requirements, and different refund methods. Numbers are compared only when the subject, currency, unit, and time anchor match. |
| Conditions and inconsistent policy | Flag a dropped condition when the next policy sentence explicitly qualifies a rule. Show both quotes when the policy gives incompatible values for the same fact. |
| Closest evidence | Rank shared content words for review. With zero overlap, flag the claim as off topic. |

If you pass a question, the checker can look for five kinds of facts: return timing, receipt requirements, return fees, refund timing, and refund methods. It reports a detail as covered, incorrect, potentially missing, or unclear. Broad questions and policy wording outside these patterns may leave the coverage check with no specific requirements to report.

## Where it gets things wrong

- **False support.** The checker handles explicit follow-on wording like “This rule applies only to unopened items.” It can still miss an exception in a different section, such as a separate heading that excludes sale items.
- **Missed support.** “You have 30 days to send it back” might be a faithful paraphrase of “The return window is 30 days.” The checker marks it unsupported and shows the closest quote for review.
- Sentence splitting can miss uncommon abbreviations or group several facts into one claim. The rules also leave ranges, time unit conversions, and unrecognized conditions for review.

**One change I’d make.** I’d evaluate a semantic entailment model on a small labeled set of paraphrases, changed numbers, negations, and dropped conditions. I’d compare its mistakes with this baseline before changing how the checker assigns verdicts.
