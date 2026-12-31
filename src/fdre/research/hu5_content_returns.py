"""Evaluate fixed disclosure predictions against paired returns or volatility."""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from math import sqrt
from pathlib import Path
from zoneinfo import ZoneInfo

from fdre.research.experiments.event_study import FilingEvent
from fdre.research.hu5_content_prices import PRICE_SHA256, load_content_prices
from fdre.research.hu5_content_volatility import VolatilityPair, _measure_windows
from fdre.research.hu5_frozen_cohort import FROZEN_OUTCOME_MAPPING_ID
from fdre.research.hu5_quarterly_returns import (
    _BOOTSTRAPS,
    _SEED,
    ReturnPair,
    _decision,
    _issuer_interval,
    quarterly_windows,
    rank_correlations,
)
from fdre.research.hu5_risk_content import Disclosure, check_sample, reserved_filings
from fdre.research.signals.study import _spearman

PREDICTIONS_SHA256 = "37bdde2d5a30ce5b570ce8e574162cb48d20e62add55b0a23c03b3c2530acf60"


def load_disclosures(path: Path) -> tuple[list[Disclosure], int, int]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PREDICTIONS_SHA256:
        raise ValueError("Risk predictions differ from the frozen run")
    payload = json.loads(raw)
    scores = [Disclosure(**row) for row in payload["scores"]]
    check_sample([s.accession for s in scores])
    return scores, payload["missing_section"], payload["no_new_sentences"]


@dataclass(frozen=True)
class ContentReturn(ReturnPair):
    """Original is negative word count, corrected is negative mean support for harm."""

    churn: float
    v4: float


def _outcomes(
    scores: list[Disclosure], cache: Path, *, volatility: bool
) -> list[ContentReturn | VolatilityPair]:
    cohort = reserved_filings()
    filings = []
    for score in scores:
        row = cohort[score.accession]
        if row.prior.accession_number != score.prior:
            raise ValueError(f"Prior filing changed for {score.accession}")
        event = FilingEvent(
            ticker=row.current.ticker or "",
            accession_number=score.accession,
            available_at=row.current.available_at,
            max_source_available_at=max(
                f.available_at for f in (row.current, row.prior, row.earlier)
            ),
        )
        filings.append((row.current, event))
    bars = load_content_prices(cache)
    windows = quarterly_windows(cache, filings, bars)
    if volatility:
        prices: dict[str, dict[date, float]] = defaultdict(dict)
        for bar in bars:
            prices[bar.ticker][bar.date] = bar.adjusted_close
        sessions = sorted(prices["SPY"])
    rows: list[ContentReturn | VolatilityPair] = []
    for score, window in zip(scores, windows, strict=True):
        if window.event.accession_number != score.accession:
            raise ValueError("Risk outcome order changed")
        chain = cohort[score.accession]
        start, end = window.benchmark
        day = window.event.available_at.astimezone(ZoneInfo("America/New_York"))
        if volatility:
            future, past = _measure_windows(
                sessions,
                day.date(),
                start.date,
                end.date,
                tuple(left.ticker for left, _ in window.components),
                prices,
            )
            rows.append(
                VolatilityPair(
                    accession=score.accession,
                    cik=chain.current.cik,
                    available_at=day.isoformat(),
                    start=start.date.isoformat(),
                    end=end.date.isoformat(),
                    original=score.words,
                    corrected=-score.content,
                    volatility=future,
                    prior_volatility=past,
                    churn=score.churn,
                )
            )
        else:
            rows.append(
                ContentReturn(
                    accession=score.accession,
                    cik=chain.current.cik,
                    available_at=day.isoformat(),
                    start=start.date.isoformat(),
                    end=end.date.isoformat(),
                    original=-score.words,
                    corrected=score.content,
                    excess_return=window.to_return().abnormal_return,
                    churn=-score.churn,
                    v4=chain.score,
                )
            )
    return rows


def _partial_rank(
    content: float | None, amount: float | None, between: float | None
) -> float | None:
    """Correlation of rank residuals after removing the linear effect of amount ranks."""
    if content is None or amount is None or between is None:
        return None
    if abs(amount) >= 1 or abs(between) >= 1:
        return None
    return (content - amount * between) / sqrt((1 - amount**2) * (1 - between**2))


def _metrics(rows: Sequence[ContentReturn | VolatilityPair]) -> dict[str, float | None]:
    amount, content, delta = rank_correlations(rows)
    outcomes = [row.outcome for row in rows]
    metrics = {
        "filings": len(rows),
        "issuers": len({r.cik for r in rows}),
        "amount": amount,
        "content": content,
        "delta": delta,
        "sentence_churn": _spearman([r.churn for r in rows], outcomes),
    }
    prior = [r.prior_volatility for r in rows if isinstance(r, VolatilityPair)]
    if prior:
        if len(prior) != len(rows):
            raise ValueError("Mixed return and volatility observations")
        metrics["prior_volatility"] = _spearman(prior, outcomes)
    else:
        metrics["corrected_v4"] = _spearman(
            [r.v4 for r in rows if isinstance(r, ContentReturn)], outcomes
        )
    return metrics


def content_report(rows: Sequence[ContentReturn | VolatilityPair]) -> dict[str, object]:
    metrics = _metrics(rows)
    by_quarter = {q: _metrics([r for r in rows if r.quarter == q]) for q in ("2026Q2", "2026Q3")}
    interval = _issuer_interval(rows)
    decision = _decision(interval, [m["delta"] for m in by_quarter.values()])
    amounts = [r.original for r in rows]
    content = [r.corrected for r in rows]
    between = _spearman(amounts, content)
    partial = _partial_rank(metrics["content"], metrics["amount"], between)
    if "prior_volatility" in metrics:
        # First remove word count from all three ranks, then remove past volatility.
        prior = [r.prior_volatility for r in rows if isinstance(r, VolatilityPair)]
        amount_prior = _spearman(amounts, prior)
        partial = _partial_rank(
            partial,
            _partial_rank(metrics["prior_volatility"], metrics["amount"], amount_prior),
            _partial_rank(_spearman(content, prior), between, amount_prior),
        )
    return {
        **metrics,
        "by_quarter": by_quarter,
        "first_entry": min(r.start for r in rows),
        "last_exit": max(r.end for r in rows),
        "partial_rank_correlation": partial,
        "issuer_bootstrap": {"draws": _BOOTSTRAPS, "seed": _SEED, "delta_95pct": interval},
        "decision": {"improved": "content", "deteriorated": "amount"}.get(decision, decision),
    }


def evaluate_content(
    predictions: Path, cache: Path, *, save_pairs: bool, volatility: bool = False
) -> dict[str, object]:
    scores, missing, unchanged = load_disclosures(predictions)
    rows = _outcomes(scores, cache, volatility=volatility)
    report = content_report(rows)
    raw = "".join(json.dumps(asdict(r), sort_keys=True, allow_nan=False) + "\n" for r in rows)
    if save_pairs:
        filename = "paired-volatility.jsonl" if volatility else "paired-returns.jsonl"
        with (cache / filename).open("x", encoding="utf-8") as output:
            output.write(raw)
    return {
        "study": "hu5-risk-volatility-v1" if volatility else "hu5-risk-content-v1",
        "window": "issuer volatility 1:63" if volatility else "SPY 1:63",
        "outcome_mapping_id": FROZEN_OUTCOME_MAPPING_ID,
        "price_sha256": PRICE_SHA256,
        "predictions_sha256": PREDICTIONS_SHA256,
        "paired_rows_sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "missing_section": missing,
        "no_new_sentences": unchanged,
        "added_sentences": sum(s.sentences for s in scores),
        **report,
    }
