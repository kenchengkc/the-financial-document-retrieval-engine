from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import product
from typing import Any

from fdre.research.financial_facts import CanonicalMetric, FinancialFactQuery
from fdre.retrieval.query import SearchFilters

from .state import AnswerWorkflowState

REQUIRES_FINANCIAL_FACTS_PATTERN = re.compile(
    r"\b(?:compare|comparison|versus|vs\.?|year-over-year|yoy)\b"
    r"|\b(?:revenue|sales|net income|earnings|eps|assets?|liabilities?|"
    r"margin|cash flow)\s+growth\b"
    r"|\bgrowth\s+(?:in|of)\s+(?:revenue|sales|net income|earnings|eps|"
    r"assets?|liabilities?|margin|cash flow)\b",
    re.I,
)
UNSUPPORTED_REQUIRED_FINANCIAL_FACT_METRIC_PATTERN = re.compile(
    r"\b(?:assets?|liabilities?|margin)\b",
    re.I,
)
GROWTH_FINANCIAL_FACTS_PATTERN = re.compile(
    r"\b(?:growth|year-over-year|yoy)\b",
    re.I,
)
REQUESTED_FINANCIAL_FACT_METRICS: tuple[tuple[CanonicalMetric, re.Pattern[str]], ...] = (
    ("revenue", re.compile(r"\b(?:revenue|sales)\b", re.I)),
    ("operating_income", re.compile(r"\boperating income\b", re.I)),
    ("net_income", re.compile(r"\bnet income\b|\bearnings\b(?!\s+per\s+share)", re.I)),
    ("eps", re.compile(r"\b(?:eps|earnings per share)\b", re.I)),
    (
        "operating_cash_flow",
        re.compile(r"\b(?:operating cash flow|cash flow from operations)\b", re.I),
    ),
    ("capex", re.compile(r"\b(?:capex|capital expenditures?)\b", re.I)),
    ("debt", re.compile(r"\bdebt\b", re.I)),
    ("cash", re.compile(r"\bcash\b(?!\s+flow)", re.I)),
    ("shares", re.compile(r"\b(?:weighted average )?shares outstanding\b", re.I)),
)


@dataclass(frozen=True, slots=True)
class FinancialFactRequirements:
    query: FinancialFactQuery
    required: bool
    growth: bool
    skip_reason: str | None

    @classmethod
    def for_state(cls, state: AnswerWorkflowState) -> FinancialFactRequirements | None:
        if "financial_facts" not in state.get("route", []):
            return None
        question = state["user_query"]
        filters = SearchFilters.model_validate(state.get("filters", {}))
        metrics = [
            metric
            for metric, pattern in REQUESTED_FINANCIAL_FACT_METRICS
            if pattern.search(question)
        ]
        required = bool(REQUIRES_FINANCIAL_FACTS_PATTERN.search(question))
        skip_reason = None
        if not filters.tickers:
            skip_reason = "issuer_scope_required"
        elif required and UNSUPPORTED_REQUIRED_FINANCIAL_FACT_METRIC_PATTERN.search(question):
            skip_reason = "unsupported_required_metric"
        return cls(
            query=FinancialFactQuery(
                tickers=filters.tickers, metrics=metrics, as_of=filters.as_of, limit=20
            ),
            required=required,
            growth=bool(GROWTH_FINANCIAL_FACTS_PATTERN.search(question)),
            skip_reason=skip_reason,
        )

    def abstention_reason(self, facts: list[dict[str, Any]]) -> str | None:
        if not self.required:
            return None
        if not facts:
            return "Structured financial facts required by the question are unavailable."

        tickers = {ticker.upper() for ticker in self.query.tickers}
        metrics: set[str | None] = set(self.query.metrics)
        # With no named metric, any fact can supply a period for the issuer.
        requested_pairs = set(product(tickers, metrics or {None}))
        covered_tickers: set[str] = set()
        covered_metrics: set[str] = set()
        periods_by_pair: dict[tuple[str, str | None], set[object]] = {}
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            metric = fact.get("canonical_metric")
            if isinstance(metric, str):
                covered_metrics.add(metric)
            ticker = fact.get("ticker")
            if not isinstance(ticker, str):
                continue
            ticker = ticker.upper()
            covered_tickers.add(ticker)
            pair = (ticker, metric if metrics and isinstance(metric, str) else None)
            if pair in requested_pairs:
                periods = periods_by_pair.setdefault(pair, set())
                if self.growth and fact.get("period_end") is not None:
                    periods.add(fact["period_end"])

        incomplete = "Structured financial facts required by the question are incomplete for "
        if not tickers or not tickers.issubset(covered_tickers):
            return incomplete + "the requested issuers."
        if not metrics.issubset(covered_metrics):
            return incomplete + "the requested metrics."
        if not requested_pairs.issubset(periods_by_pair):
            return incomplete + "the requested issuer and metric combinations."
        if self.growth and any(len(periods) < 2 for periods in periods_by_pair.values()):
            return (
                "Structured financial facts required by the question do not cover "
                "enough periods to measure growth."
            )
        return None
