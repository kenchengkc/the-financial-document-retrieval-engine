"""Check the delivered answer against the question, independently of its citations."""

import math
import re
from collections.abc import Callable
from enum import StrEnum


class Decision(StrEnum):
    PASS = "pass"
    TOO_LONG = "too_long"
    UNLIKELY_ANSWER = "unlikely_answer"
    SEPARATE_COUNTS = "separate_counts"
    CHANGE_ONLY = "change_only"
    AMBIGUOUS_SCALE = "ambiguous_scale"
    MISSING_SITE = "missing_site"


RelevanceCheck = Callable[[str, str], Decision]

_INTERSECTION = re.compile(r"\b(?:both\b.+\band|at the same (?:site|location|store))\b", re.I)
_JOINT = re.compile(r"\b(?:both|also|overlap|jointly|intersection|same location)\b", re.I)
_COUNT = re.compile(r"\b\d[\d,]*\s+(?:had|have|with|were|are|operated)\b", re.I)
_CHANGE = re.compile(
    r"\b(?:change|increase|decrease|grow|grew|growth|rose|rise|fall|fell|decline|drop|"
    r"reduction|higher|lower|more|less|difference|compare|add|gain|lose|lost)\w*\b",
    re.I,
)
_DELTA = re.compile(
    r"\b(?:increased?|decreased?|grew|rose|fell|declined?|dropped|reduced) (?:by|of) "
    r"[$€£\d]",
    re.I,
)
_LEVEL = re.compile(
    r"\b(?:to|was|were|totaled|stood at|reached) (?:a record |approximately |nearly |about )?"
    r"(?!(?:19|20)\d{2}\b)[$€£\d]",
    re.I,
)
_AGGREGATE = re.compile(
    r"\b(?:authorization|sales|revenues?|income|debt|expenses?|backlog|assets|liabilities)\b",
    re.I,
)
_SHORT_AMOUNT = re.compile(r"\$\s*\d{1,3}\.\d(?!\d|\s*(?:k|mm?|bn?|tn?)\b)", re.I)
_SCALE = re.compile(r"\b(?:thousand|million|billion|trillion|per|each)\b", re.I)
_SITE = re.compile(r"\b([A-Z][\w-]+) (?:mine|plant|refinery|factory|terminal)\b")


def assess(question: str, answer: str, logit: float | None) -> Decision:
    """Reject a strong negative QNLI score or a known mismatch in the requested quantity."""
    if logit is None:
        return Decision.TOO_LONG
    if not math.isfinite(logit):
        raise ValueError("expected a finite relevance score")
    if logit < -4:
        return Decision.UNLIKELY_ANSWER
    question, answer = " ".join(question.split()), " ".join(answer.split())
    if (
        _INTERSECTION.search(question)
        and not _JOINT.search(answer)
        and len(_COUNT.findall(answer)) >= 2
    ):
        return Decision.SEPARATE_COUNTS
    if _DELTA.search(answer) and not _LEVEL.search(answer) and not _CHANGE.search(question):
        return Decision.CHANGE_ONLY
    # An abbreviated dollar amount copied without a financial statement's scale
    # can be off by millions. Per-unit prices have a different interpretation.
    if (
        _AGGREGATE.search(question)
        and _SHORT_AMOUNT.search(answer)
        and not _SCALE.search(question)
        and not _SCALE.search(answer)
    ):
        return Decision.AMBIGUOUS_SCALE
    for site in _SITE.findall(question):
        if site.casefold() in {"which", "what", "whose", "the", "each", "a"}:
            continue
        if not re.search(rf"\b{re.escape(site)}\b", answer, re.I):
            return Decision.MISSING_SITE
    return Decision.PASS
