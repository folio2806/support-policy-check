# Grounded or Not

This checker compares an AI support answer with a policy document. It prints a verdict for each claim and shows the policy sentence that informed it. An optional customer question lets it flag potentially missing facts. The example policy is fictional.

## Demo

The first run checks a mixed answer and flags a missing receipt requirement. The second catches a change from 30 to 60 days.

![Terminal demo showing a supported claim, an invented shipping label, a missing receipt requirement, and a contradicted return window](demo.gif)

## Run it

From the repository root with Python 3.11 or newer:

```sh
python checker.py --reference examples/policy.txt --answer examples/mixed.txt --question "How long do I have to return it, and do I need a receipt?"
```

The example output shows one supported claim, one unsupported claim, and a potentially missing receipt requirement.

```text
1. [SUPPORTED] The return window is 30 days.
   Matches the policy wording.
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
| `mixed.txt` | The return window is supported. The prepaid label claim is unsupported. |
| `contradiction.txt` | The claim changes the return window from 30 to 60 days. |
| `off_topic.txt` | The claim is unsupported and shares no content words with the policy. |

Run the tests with `python -m unittest -v`. They exercise all five fixtures, omissions, ambiguous policy wording, changes in numbers and negation, and the CLI’s output and file errors.

## How it decides

1. Read each sentence or bullet as one claim. Compare it with policy sentences after normalizing capital letters, whitespace, and final periods or exclamation marks. A match is **supported**.
2. Look for a direct change to a number in a simple statement, or a flip caused by adding or removing `not` before a predicate such as `required`. Report these as **contradicted** and show the conflicting policy quote.
3. Report other claims as **unsupported**. Shared content words help choose a quote for review. When there are no shared content words, the checker flags the claim as off topic by word overlap.
4. If a question asks about return timing or receipt requirements, look for a single policy sentence for each requested detail. Report whether the answer covers it, contradicts it, or potentially leaves it out. A broad question has no specific inferred requirements.

## Where it gets things wrong

- **False support.** Suppose the policy says “Returns are accepted for 30 days. This rule applies only to unopened items.” The checker can support an answer that repeats the first sentence while dropping the condition in the next sentence.
- **Missed support.** “You have 30 days to send it back” might be a faithful paraphrase of “The return window is 30 days.” The checker marks it unsupported and shows the closest quote for review.
- Sentence splitting can miss abbreviations or combine multiple facts into one claim. The question rules cover two intents in this example domain. Other topics and compound questions can require human review.

**One change I’d make.** I’d evaluate a semantic entailment model on a small labeled set of paraphrases, changed numbers, negations, and dropped conditions. I’d compare its mistakes with this baseline before changing how the checker assigns verdicts.
