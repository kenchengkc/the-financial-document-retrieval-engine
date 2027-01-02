"""Conservative citation selection for single-claim filing experiments."""

from __future__ import annotations

import re
from decimal import Decimal

from fdre.answering.extractive import split_sentences
from fdre.evals.local_nli import ContextTooLongError, Predictor
from fdre.retrieval.query import RetrievalCandidate

# Preserve the scale as printed. A year or a share count cannot justify a dollar figure.
_QUANTITY = re.compile(
    r"(?P<sign>[-\u2212(]\s*)?"
    r"(?P<currency>\b(?:usd|eur|gbp|jpy|cny|cad|aud|hkd|sgd|inr|chf)|"
    r"\b(?:us|hk|ca|c|a|s|nz)\$|[$€£¥₹])?\s*(?P<minus>[-\u2212])?"
    r"(?P<number>(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?|\.\d+)"
    r"(?:\s*(?P<unit>thousand\b|million\b|billion\b|trillion\b|(?:k|mm?|bn?|tn?)\b|"
    r"%|percentage points?\b|percent\b|basis points?\b|bps\b))?",
    re.I,
)
_POLARITY = re.compile(
    r"\b(?P<term>tax (?:expense|provision|benefit)|(?:operating|net) (?:income|profit|loss)|"
    r"rose|increased|decreased|fell)(?: of| by| was| to)?\s*$",
    re.I,
)
_OPPOSITES = (
    ({"tax expense", "tax provision"}, {"tax benefit"}),
    (
        {"net income", "net profit", "operating income", "operating profit"},
        {"net loss", "operating loss"},
    ),
    ({"rose", "increased"}, {"fell", "decreased"}),
)

Quantity = tuple[Decimal, str, str]


def _amounts(text: str) -> dict[Quantity, set[str]]:
    amounts: dict[Quantity, set[str]] = {}
    for match in _QUANTITY.finditer(text):
        value = Decimal(match["number"].replace(",", ""))
        if match["sign"] or match["minus"]:
            value = value.copy_negate()
        unit = (match["unit"] or "").casefold()
        if unit == "percent":
            unit = "%"
        currency = (match["currency"] or "").casefold()
        terms = amounts.setdefault((value, currency, unit), set())
        if term := _POLARITY.search(text, 0, match.start()):
            terms.add(term["term"].casefold())
    return amounts


def _compatible(expected: dict[Quantity, set[str]], text: str) -> bool:
    actual = _amounts(text)
    for value, terms in expected.items():
        if value not in actual:
            return False
        for left, right in _OPPOSITES:
            if (terms & left and actual[value] & right) or (terms & right and actual[value] & left):
                return False
    # In a simple parallel series, preserve the pairing even when a claim
    # repeats just one amount. Do not infer periods for uneven series.
    years = [q for q in actual if not q[1] and not q[2] and 1900 <= q[0] < 2100]
    if len(years) > 1:
        groups: dict[tuple[str, str], list[Quantity]] = {}
        for q in actual:
            if q not in years:
                groups.setdefault((q[1], q[2]), []).append(q)
        for values in groups.values():
            if len(values) == len(years):
                periods = dict(zip(values, years, strict=True))
                claimed = [periods[q] for q in expected if q in periods]
                if claimed and claimed != [q for q in expected if q in years]:
                    return False
    return True


def supported_source(
    claim: str, chosen: RetrievalCandidate, evidence: list[RetrievalCandidate], predict: Predictor
) -> RetrievalCandidate | None:
    """Accept the proposed source or recover a unique numeric match within the filing."""
    expected = _amounts(claim)

    def supported(candidate: RetrievalCandidate) -> bool:
        issuer = candidate.metadata.get("company_name") or ""
        ticker = candidate.metadata.get("ticker") or ""
        for sentence in split_sentences(candidate.text):
            if not sentence or not _compatible(expected, sentence):
                continue
            try:
                _, entailment, _ = predict(f"{issuer} ({ticker}): {sentence}", claim)
            except ContextTooLongError:
                continue
            if entailment >= 0.9:
                return True
        return False

    if supported(chosen):
        return chosen
    accession = chosen.metadata.get("accession_number")
    ticker = chosen.metadata.get("ticker")
    if not expected or not accession or not ticker:
        return None
    matches = [
        item
        for item in evidence
        if item.chunk_id != chosen.chunk_id
        and item.metadata.get("accession_number") == accession
        and item.metadata.get("ticker") == ticker
        and supported(item)
    ]
    return matches[0] if len(matches) == 1 else None
