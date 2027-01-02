"""Rank sentences within the evidence already selected for an extractive answer."""

from __future__ import annotations

import re
from calendar import month_name
from itertools import pairwise

from fdre.indexing.sparse_index import SPARSE_STOPWORDS
from fdre.retrieval.bm25 import tokenize
from fdre.retrieval.query import RetrievalCandidate

_BOUNDARY = re.compile(
    r"(?<!\b[A-Z]\.)(?<!\bInc\.)(?<!\bCorp\.)(?<!\bCo\.)"
    r"(?:(?<=[.!?])|(?<=[.!?][”\"]))\s+"
)
_DATE = re.compile(r"\b(?:" + "|".join(month_name[1:]) + r") \d{1,2},? \d{4}\b", re.I)
_SHARE_COUNT = re.compile(
    r"(?<![.$,\d])(?<!\$ )\b(?:\d{1,3}(?:,\d{3})+|\d{5,})\b"
    r"(?=\s+(?:common )?shares\b|\s*[.!?]?$)",
    re.I,
)
_AMOUNT = re.compile(r"\$\s*\d|\d\s+(?:million|billion|thousand|dollars)\b", re.I)
_METRIC = re.compile(
    r"\b(?:income tax(?:es)?|operating income|net income|net sales|sales and revenues?|"
    r"revenues?|cash flow)\b",
    re.I,
)
_AMOUNT_QUERY = re.compile(
    r"\b(?:how much|dollar amount|what amount)\b"
    rf"|\bwhat (?:was|were) (?:the )?(?:\d{{4}} )?(?:provision for )?{_METRIC.pattern}"
    r"(?: provision| benefit| expense)?"
    r"(?=$|[?.,]|\s+(?:for|of|in|at|during|from|on|reported|attributable)\b)"
    rf"|\bwhat {_METRIC.pattern} did\b",
    re.I,
)
_EARNINGS_QUERY = re.compile(r"\b(?:earnings|eps|financial results?|quarterly results?)\b", re.I)
_EARNINGS_EVIDENCE = re.compile(
    r"\b(?:net income|earnings per share|diluted eps|revenue)\b"
    r".{0,100}(?:\$|%|\d)",
    re.I,
)


def _content_words(text: str) -> list[str]:
    return [word for word in tokenize(text) if len(word) > 1 and word not in SPARSE_STOPWORDS]


def split_sentences(text: str) -> list[str]:
    return _BOUNDARY.split(" ".join(text.split()))


def select_sentences(
    question: str, candidates: list[RetrievalCandidate], limit: int
) -> list[tuple[RetrievalCandidate, str]]:
    """Keep one sentence per source. Break ties in retrieval and reading order."""
    words = _content_words(question)
    terms = set(words)
    pairs = set(pairwise(words))
    earnings = _EARNINGS_QUERY.search(question)
    metric = _METRIC.search(question) if _AMOUNT_QUERY.search(question) else None
    years = {word for word in words if re.fullmatch(r"(?:19|20)\d\d", word)}
    dates = _DATE.findall(question.casefold().replace(",", ""))
    share_date = (
        dates[0]
        if len(dates) == 1 and {"common", "outstanding"} <= terms and terms & {"shares", "share"}
        else None
    )

    def score(sentence: str) -> tuple[bool, int]:
        tokens = _content_words(sentence)
        overlap = terms.intersection(tokens)
        phrases = pairs.intersection(pairwise(tokens))
        # A rounded trading summary can repeat more query words than the precise
        # count on the cover. Prefer an integer for the requested observation date.
        exact_count = bool(
            share_date
            and share_date in sentence.casefold().replace(",", "")
            and {"common", "outstanding"} <= overlap
            and "shares" in tokens
            and _SHARE_COUNT.search(sentence)
        )
        reported_amount = bool(
            metric
            and metric[0].casefold() in sentence.casefold()
            and (not years or years.intersection(tokens))
            and _AMOUNT.search(sentence)
        )
        preferred = (
            exact_count or reported_amount or bool(earnings and _EARNINGS_EVIDENCE.search(sentence))
        )
        return preferred, len(overlap) + len(phrases) if len(overlap) >= 2 else 0

    choices = []
    for candidate in candidates:
        sentences = split_sentences(candidate.text)
        best = max(sentences, key=score).lstrip("• ").removeprefix("- ")
        if best:
            claim = best if best[-1] in ".!?" else f"{best}."
            choices.append((candidate, claim))
    choices.sort(key=lambda choice: score(choice[1]), reverse=True)
    return choices[:limit]
