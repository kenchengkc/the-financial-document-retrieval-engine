from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document
from fdre.retrieval.query import PreprocessedQuery, RouteName, SearchFilters
from fdre.retrieval.scope import retrieval_indexable_document_clause

FORM_PATTERNS = {
    "10-K": re.compile(r"\b(?:10-k|annual report)\b", re.I),
    "10-Q": re.compile(
        r"\b(?:10-q|quarterly report|last quarter|latest quarter)\b",
        re.I,
    ),
    "8-K": re.compile(r"\b8-k\b", re.I),
}
SECTION_PATTERNS = {
    "Risk Factors": re.compile(r"\brisk factors?\b", re.I),
    "MD&A": re.compile(r"\b(?:md&a|management(?:'s|\u2019s) discussion)\b", re.I),
    # "business" is ordinary semantic content in many questions. Only treat it as
    # an SEC section constraint when the user explicitly names the section/item.
    "Business": re.compile(
        r"\b(?:business\s+section|section\s+(?:on|titled)\s+business|"
        r"item\s+1\b(?:[.:\s-]*business\b)?)",
        re.I,
    ),
    "Financial Statements": re.compile(r"\bfinancial statements?\b", re.I),
    "Legal Proceedings": re.compile(r"\blegal proceedings?\b", re.I),
    "Controls and Procedures": re.compile(
        r"\b(?:controls? and procedures|disclosure controls?|"
        r"internal controls?(?: over financial reporting)?)\b",
        re.I,
    ),
}
TABLE_PATTERN = re.compile(r"\b(?:table|tabular|rows?|columns?|segment revenue)\b", re.I)
FIGURE_PATTERN = re.compile(r"\b(?:chart|figure|graph)\b", re.I)
FACT_PATTERN = re.compile(
    r"\b(?:revenue|net income|assets|liabilities|growth|margin|cash flow|compare)\b",
    re.I,
)
FINANCIAL_RESULTS_PATTERN = re.compile(
    r"\b(?:earnings|eps|financial results?|quarterly results?)\b",
    re.I,
)
LATEST_FILING_PATTERN = re.compile(r"\b(?:latest|most recent|last)\b", re.I)
YEAR_PATTERN = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_SUPPORTED_FORM_TOKEN_PATTERN = re.compile(r"\b(?:10-K|10-Q|8-K)\b", re.I)


@dataclass(frozen=True, slots=True)
class CompanyReference:
    ticker: str
    name: str


@dataclass(frozen=True, slots=True)
class CompanyReferenceIndex:
    known_tickers: frozenset[str]
    alias_owners: tuple[tuple[str, frozenset[str]], ...]
    ticker_names: tuple[tuple[str, str], ...]


def load_company_references(session: Session) -> list[CompanyReference]:
    return [
        CompanyReference(ticker=company.ticker, name=company.name)
        for company in session.scalars(
            select(Company)
            .where(Company.ticker.is_not(None))
            .order_by(Company.ticker)
        )
        if company.ticker is not None
    ]


@lru_cache(maxsize=16)
def _company_reference_index(
    companies: tuple[CompanyReference, ...],
) -> CompanyReferenceIndex:
    known_tickers = frozenset(company.ticker.upper() for company in companies)
    alias_owners: dict[str, set[str]] = {}
    for company in companies:
        ticker = company.ticker.upper()
        for alias in _company_aliases(company.name):
            alias_owners.setdefault(alias, set()).add(ticker)
    return CompanyReferenceIndex(
        known_tickers=known_tickers,
        alias_owners=tuple(
            sorted(
                (alias, frozenset(owners))
                for alias, owners in alias_owners.items()
            )
        ),
        ticker_names=tuple(
            (company.ticker.upper(), company.name)
            for company in companies
        ),
    )


def preprocess_query(
    query: str,
    *,
    companies: Iterable[CompanyReference] = (),
    filters: SearchFilters | None = None,
) -> PreprocessedQuery:
    cleaned = " ".join(query.split())
    if not cleaned:
        raise ValueError("query must not be empty")
    company_tuple = tuple(companies)
    company_index = _company_reference_index(company_tuple)
    ticker_detection_text = _SUPPORTED_FORM_TOKEN_PATTERN.sub(" ", cleaned)
    ticker_detection_text = re.sub(r"(?:\b[A-Z]\.\s*){2,}", " ", ticker_detection_text)
    # Treat a share class as part of the symbol. The A in BRK-A is not Agilent.
    detected_tickers = set()
    known = company_index.known_tickers
    for token in re.findall(r"\b[A-Z]{1,5}(?:[.-][A-Z])?\b(?!-\d)", ticker_detection_text):
        if token in known:
            detected_tickers.add(token)
        elif token.replace(".", "-") in known:
            detected_tickers.add(token.replace(".", "-"))
        elif token.replace("-", ".") in known:
            detected_tickers.add(token.replace("-", "."))
        elif "-" in token:
            left, right = token.split("-")
            if left in known:  # A comparison such as GM-F.
                detected_tickers.add(left)
                if right in known:
                    detected_tickers.add(right)
    normalized_query = _normalize_company_text(cleaned)
    # "Morgan Stanley" should not also match the one-word alias of Stanley
    # Black & Decker. Keep separate, non-overlapping mentions of either issuer.
    matches = [
        (match.span(), owners)
        for alias, owners in company_index.alias_owners
        if len(owners) == 1 and alias in normalized_query
        for match in re.finditer(rf"\b{re.escape(alias)}\b", normalized_query)
    ]
    covered_until = 0
    for (_, end), owners in sorted(matches, key=lambda m: (m[0][0], -m[0][1])):
        if end > covered_until:
            detected_tickers.update(owners)
            covered_until = end

    detected_forms = [
        form_type for form_type, pattern in FORM_PATTERNS.items() if pattern.search(cleaned)
    ]
    detected_sections = [
        section for section, pattern in SECTION_PATTERNS.items() if pattern.search(cleaned)
    ]
    element_types: list[str] = []
    routes: list[RouteName] = ["text"]
    if TABLE_PATTERN.search(cleaned):
        element_types.append("table")
        routes.append("tables")
    if FIGURE_PATTERN.search(cleaned):
        element_types.append("figure")
    if FACT_PATTERN.search(cleaned):
        routes.append("financial_facts")
    if FINANCIAL_RESULTS_PATTERN.search(cleaned):
        routes.extend(["tables", "financial_facts"])

    base_filters = filters or SearchFilters()
    detected_years = sorted({int(value) for value in YEAR_PATTERN.findall(cleaned)})
    date_updates: dict[str, date] = {}
    if (
        detected_years
        and base_filters.filing_date_from is None
        and base_filters.filing_date_to is None
    ):
        date_updates = {
            "filing_date_from": date(min(detected_years), 1, 1),
            "filing_date_to": date(max(detected_years), 12, 31),
        }
    merged_filters = base_filters.model_copy(
        update={
            "tickers": sorted(set(base_filters.tickers) | detected_tickers),
            "form_types": sorted(set(base_filters.form_types) | set(detected_forms)),
            "sections": sorted(set(base_filters.sections) | set(detected_sections)),
            "element_types": sorted(
                set(base_filters.element_types) | set(element_types)
            ),
            **date_updates,
        }
    )
    section_query = (
        f"{cleaned} {' '.join(detected_sections)}" if detected_sections else cleaned
    )
    # Expand detected tickers to their issuer names so a ticker-only query
    # ("AAPL margins") also matches passages that spell out "Apple Inc".
    ticker_names = dict(company_index.ticker_names)
    company_terms = " ".join(
        ticker_names[ticker]
        for ticker in sorted(detected_tickers)
        if ticker in ticker_names
    )
    company_expansion = (
        f"{cleaned} {company_terms}".strip() if company_terms else cleaned
    )
    rewritten = [cleaned, company_expansion, section_query]
    # Finance-suffix expansion helps single-name recall, but on unfiltered
    # thematic queries it doubles full-corpus dense+sparse work for little gain.
    if merged_filters.tickers:
        rewritten.append(
            f"{cleaned} SEC filing financial results risks management commentary"
        )
    return PreprocessedQuery(
        original_query=cleaned,
        rewritten_queries=list(dict.fromkeys(rewritten)),
        filters=merged_filters,
        routes=list(dict.fromkeys(routes)),
    )


_DISCLOSURE_TIME = re.compile(
    r"\b(?:filings?|files?|filed|submit(?:ted)?|publish(?:ed)?|available|"
    r"as[- ](?:of|at)|before|after|through|public(?:ly)?|known|know|knew|disclos\w*|"
    r"reported|announce[ds]?|release[ds]?|reveal(?:ed)?|"
    r"by(?! how)|prior|since|until|latest|last|most recent)\b",
    re.I,
)
_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
_REPORTING_PERIOD = re.compile(
    r"\b(?:fiscal|year ended|(?:19|20)\d\d annual report|(?:for|between|during) (?:19|20)\d\d|"
    rf"in {_MONTH} (?:19|20)\d\d)\b",
    re.I,
)
_OBSERVATION_DATE = re.compile(
    r"\b(?:"
    r"(?:year[- ]end|end of|quarter of) (?:19|20)\d\d|"
    rf"(?:on|at) {_MONTH} \d{{1,2}},? (?:19|20)\d\d)\b",
    re.I,
)
_COMMUNICATION = re.compile(r"\b(?:issue[ds]?|says?|said|state[ds]?|report|told|tell)\b", re.I)
_ACTIVITY = re.compile(
    r"\b(?:income|sales|revenues?|expenses?|costs?|earnings|profits?|loss(?:es)?|"
    r"cash flow|tax(?:es)?|impairment|spend|spent|ship(?:ped)?|dividends?|"
    r"capital expenditures?|employees?|operat(?:e|ed)|acquir(?:e|ed))\b",
    re.I,
)


def _is_reporting_period(query: str) -> bool:
    if _DISCLOSURE_TIME.search(query):
        return False
    if _OBSERVATION_DATE.search(query):
        # A dated statement can be a publication constraint even without the word "filed".
        return not _COMMUNICATION.search(query)
    return bool(
        _REPORTING_PERIOD.search(query)
        or (_ACTIVITY.search(query) and re.search(r"\b(?:in|the) (?:19|20)\d\d\b", query, re.I))
    )


def preprocess_answer_query(session: Session, query: str) -> PreprocessedQuery:
    """An activity in December may first appear in a report filed the next year."""
    result = apply_latest_filing_filter(
        session, query, preprocess_query(query, companies=load_company_references(session))
    )
    inferred = result.filters
    # Once issuer scope is fixed, issuer-name and finance-suffix expansions can
    # reward boilerplate above passages that match the actual question.
    if inferred.tickers:
        result = result.model_copy(update={"rewritten_queries": result.rewritten_queries[:1]})
    query = result.original_query
    start, end = inferred.filing_date_from, inferred.filing_date_to
    if (
        len(inferred.tickers) != 1
        or not start
        or not end
        or inferred.accession_numbers
        or inferred.as_of
        or not _is_reporting_period(query)
    ):
        return result
    accessions = session.scalars(
        select(Document.accession_number)
        .join(Company, Document.company_id == Company.id)
        .where(
            Company.ticker == inferred.tickers[0],
            retrieval_indexable_document_clause(),
            or_(
                Document.filing_date.between(start, end),
                Document.period_end_date.between(start, end),
            ),
        )
        .order_by(Document.id)
    ).all()
    if not accessions:
        return result
    filters = inferred.model_copy(
        update={
            "accession_numbers": list(accessions),
            "filing_date_from": None,
            "filing_date_to": None,
        }
    )
    return result.model_copy(update={"filters": filters})


def apply_latest_filing_filter(
    session: Session,
    query: str,
    preprocessed: PreprocessedQuery,
) -> PreprocessedQuery:
    """Constrain a single-issuer query to its newest indexed filing.

    A global filing-date sort is not enough: repeated disclosure can make an
    older filing outrank the current one. Only resolve unambiguous issuer/form
    queries, and preserve explicit date bounds supplied by API callers.
    """
    filters = preprocessed.filters
    if (
        not LATEST_FILING_PATTERN.search(query)
        or len(filters.tickers) != 1
        or len(filters.form_types) != 1
        or filters.filing_date_from is not None
        or filters.filing_date_to is not None
    ):
        return preprocessed

    statement = (
        select(Document.filing_date)
        .join(Company, Document.company_id == Company.id)
        .join(Chunk, Chunk.document_id == Document.id)
        .where(
            Company.ticker == filters.tickers[0],
            Document.form_type == filters.form_types[0],
            Document.filing_date.is_not(None),
            retrieval_indexable_document_clause(),
        )
    )
    if filters.as_of is not None:
        statement = statement.where(Document.available_at <= filters.as_of)
    if filters.amendment_policy == "exclude":
        statement = statement.where(Document.is_amendment.is_(False))
    elif filters.amendment_policy == "only":
        statement = statement.where(Document.is_amendment.is_(True))

    latest_date = session.scalar(
        statement.order_by(
            Document.filing_date.desc(),
            Document.accepted_at.desc(),
        ).limit(1)
    )
    if latest_date is None:
        return preprocessed

    return preprocessed.model_copy(
        update={
            "filters": filters.model_copy(
                update={
                    "filing_date_from": latest_date,
                    "filing_date_to": latest_date,
                }
            )
        }
    )


_COMPANY_SUFFIXES = {
    "co",
    "company",
    "corp",
    "corporation",
    "inc",
    "incorporated",
    "limited",
    "ltd",
    "plc",
}
_AMBIGUOUS_SINGLE_WORD_ALIASES = {
    "a",
    "advanced",
    "all",
    "are",
    "at",
    "best",
    "block",
    "boston",
    "c",
    "day",
    "dollar",
    "electronic",
    "fair",
    "general",
    "global",
    "international",
    "on",
    "one",
    "principal",
    "target",
    "the",
    "trade",
    "united",
}


def _normalize_company_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).casefold()
    return " ".join(re.findall(r"[a-z0-9]+", normalized))


def _company_aliases(name: str) -> set[str]:
    normalized = _normalize_company_text(name)
    tokens = normalized.split()
    while tokens and tokens[-1] in _COMPANY_SUFFIXES:
        tokens.pop()
    aliases = {normalized, " ".join(tokens)}
    if len(tokens) >= 2:
        aliases.add(" ".join(tokens[:2]))
    if tokens:
        first = tokens[0]
        if len(first) >= 3 and first not in _AMBIGUOUS_SINGLE_WORD_ALIASES:
            aliases.add(first)
    return {alias for alias in aliases if alias}
