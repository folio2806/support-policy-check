"""Small, explicit rules for comparing policy facts and customer questions."""

from dataclasses import dataclass
from decimal import Decimal
import re


@dataclass(frozen=True)
class Fact:
    # A value can only conflict with another value that has the same key.
    key: tuple[str, ...]
    value: Decimal | str | bool
    intent: str | None = None


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = {word: number for number, word in enumerate(_ONES)}
for _number, _word in enumerate(_TENS, start=2):
    _WORDS[_word] = 10 * _number
    for _unit, _one in enumerate(_ONES[1:10], start=1):
        _WORDS[f"{_word} {_one}"] = 10 * _number + _unit

# Spellings may include a space or hyphen, as in twenty one or twenty-one.
_SPELLED = rf"(?:{'|'.join(_TENS)})(?:[- ](?:{'|'.join(_ONES[1:10])}))?|{'|'.join(_ONES)}"
_AMOUNT = rf"(?P<value>(?:[0-9]{{1,3}}(?:,[0-9]{{3}})+|[0-9]+)(?:\.[0-9]+)?|{_SPELLED})"
_TIME_UNIT = r"(?:(?:business|calendar) )?(?:days?|hours?|weeks?|months?|years?)"
_ANCHOR_TEXT = r" after (?:delivery|purchase|approval|receipt of the return)"
_ANCHOR = rf"(?P<anchor>{_ANCHOR_TEXT})?"
_QUANTITY = rf"(?P<currency>[$£€]\s*)?{_AMOUNT}(?P<unit> ?%| percent| {_TIME_UNIT})?"
_SCALAR = re.compile(rf"(?P<subject>[a-z]+(?:[ -][a-z]+)*) (?:is|are) {_QUANTITY}{_ANCHOR}")
_RETURN_ACTION = r"return(?: it| an item| the item| your item| the order| your order| items)?"
_RETURN_WINDOW = re.compile(
    rf"you have {_AMOUNT}(?P<unit> {_TIME_UNIT}){_ANCHOR} to {_RETURN_ACTION}"
    rf"(?P<later_anchor>{_ANCHOR_TEXT})?"
)
_REFUND_WINDOW = re.compile(rf"refunds are processed within {_AMOUNT}(?P<unit> {_TIME_UNIT}){_ANCHOR}")

_COMPLEX = re.compile(
    r"\b(?:and|or|but|if|unless|except|when|while|until|before|only|"
    r"either|neither|although|provided|maybe|typically|usually|estimated|expected)\b"
)
_POLARITY = re.compile(
    r"(?P<subject>[a-z]+(?:[ -][a-z]+)* (?:is|are)) "
    r"(?P<negative>not )?"
    r"(?P<predicate>(?:required|allowed|eligible|available|permitted|refundable)\b[^,;:!?]*)"
)
_RECEIPT_KIND = r"(?P<receipt_kind>original |paper |digital )?"
_RECEIPT_FACT = re.compile(
    rf"(?:a |the )?{_RECEIPT_KIND}receipt is (?P<requirement>required|not required|optional) "
    rf"(?:for returns?|to {_RETURN_ACTION})"
)
_RECEIPT_ACTION = re.compile(
    rf"you (?P<requirement>need|do not need|must have) (?:a |the )?{_RECEIPT_KIND}receipt to {_RETURN_ACTION}"
)
_REFUND_METHOD = re.compile(
    r"the refund method is (?:the )?(?P<method>original payment method|store credit|gift card|bank transfer|cash)"
)
_CONTRACTIONS = re.compile(r"\b(is|are|do|does)n['’]t\b")


def _number(text: str) -> Decimal:
    spelling = text.replace("-", " ")
    if spelling in _WORDS:
        return Decimal(_WORDS[spelling])
    return Decimal(text.replace(",", ""))


def _scalar_fact(match: re.Match[str], subject: str, intent: str | None = None) -> Fact | None:
    fields = match.groupdict()
    currency = (fields.get("currency") or "").strip()
    unit = (fields["unit"] or "").strip()
    anchor = fields["anchor"] or fields.get("later_anchor") or ""
    if fields["anchor"] and fields.get("later_anchor"):
        return None
    if (currency and (unit or anchor)) or (anchor and (not unit or unit in {"%", "percent"})):
        return None
    if unit == "percent":
        unit = "%"
    elif unit.endswith("s"):
        unit = unit[:-1]
    # A currency symbol is not enough to infer the currency's country.
    return Fact(("number", subject, currency, unit, anchor), _number(fields["value"]), intent)


def parse_fact(sentence: str) -> Fact | None:
    """Parse only recognized whole sentences, keeping scope and units in the key."""
    text = _CONTRACTIONS.sub(r"\1 not", sentence)
    if _COMPLEX.search(text):
        return None

    receipt = _RECEIPT_FACT.fullmatch(text) or _RECEIPT_ACTION.fullmatch(text)
    if receipt:
        required = receipt["requirement"] in {"required", "need", "must have"}
        return Fact(("receipt", receipt["receipt_kind"] or ""), required, "receipt requirement")

    method = _REFUND_METHOD.fullmatch(text)
    if method:
        return Fact(("refund method",), method["method"], "refund method")

    return_window = _RETURN_WINDOW.fullmatch(text)
    if return_window:
        return _scalar_fact(return_window, "the return window", "return timing")
    refund_window = _REFUND_WINDOW.fullmatch(text)
    if refund_window:
        return _scalar_fact(refund_window, "refunds are processed within", "refund timing")

    number = _SCALAR.fullmatch(text)
    if number:
        subject = number["subject"]
        intent = None
        if subject in {"the return window", "the return deadline"} and number["unit"]:
            if re.fullmatch(_TIME_UNIT, number["unit"].strip()):
                intent = "return timing"
        elif subject in {"the refund processing time", "the refund window"} and number["unit"]:
            if re.fullmatch(_TIME_UNIT, number["unit"].strip()):
                intent = "refund timing"
        elif subject in {"the return fee", "the restocking fee"} and number["currency"]:
            intent = "return fee"
        return _scalar_fact(number, subject, intent)

    polarity = _POLARITY.fullmatch(text)
    if polarity and not re.search(r"\b(?:not|after)\b", polarity["predicate"]):
        return Fact(("polarity", polarity["subject"], polarity["predicate"]), not polarity["negative"])
    return None


_RETURN = re.compile(r"\b(?:returns?|returned|returning)\b")
_TIMING = re.compile(
    r"\b(?:deadline|return window)\b|"
    r"\b(?:how long|when|how many days)\b.*\b(?:to return|can (?:i|we|you) return)\b"
)
_RECEIPT = re.compile(r"\breceipts?\b")
_REQUIREMENT = re.compile(r"\b(?:need(?:s|ed)?|requir(?:e|es|ed)|must)\b")
_GENERIC_RECEIPT = re.compile(
    r"(?:do (?:i|we|you) (?:still )?need (?:a|the) (?:original )?receipt|"
    r"is (?:a|the) (?:original )?receipt required)"
)
_REFUND = re.compile(r"\brefunds?\b")
_REFUND_TIMING = re.compile(r"\b(?:when|how soon|how long|how many days|processing time)\b")
_REFUND_METHOD_CUE = re.compile(
    r"\b(?:payment method|store credit|refund method|where|how (?:will|do) (?:i|we) (?:get|receive))\b"
)
_RETURN_FEE = re.compile(
    r"\b(?:restocking fee|return fee|(?:fee|pay|charge|cost)\b.*\b(?:to return|for (?:returns?|returning)))\b"
)


def question_intents(question: str) -> tuple[str, ...]:
    # Score explicit requests independently so a cue in one clause cannot trigger another.
    parts = [part.strip(" ,") for part in re.split(r"[.!?;]+|\band\b", question)]
    intents: list[str] = []
    if any(_RETURN.search(part) and _TIMING.search(part) for part in parts):
        intents.append("return timing")
    if any(
        (_RETURN.search(part) and _RECEIPT.search(part) and _REQUIREMENT.search(part))
        or _GENERIC_RECEIPT.fullmatch(part)
        for part in parts
    ):
        intents.append("receipt requirement")
    if any(_RETURN_FEE.search(part) for part in parts):
        intents.append("return fee")
    if any(_REFUND.search(part) and _REFUND_TIMING.search(part) for part in parts):
        intents.append("refund timing")
    if any(_REFUND.search(part) and _REFUND_METHOD_CUE.search(part) for part in parts):
        intents.append("refund method")
    return tuple(intents)
