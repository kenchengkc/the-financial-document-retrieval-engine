"""Evaluate fixed disclosure predictions against new, paired HU-5 outcomes."""

import hashlib
import json
from dataclasses import asdict, dataclass
from math import sqrt
from pathlib import Path
from zoneinfo import ZoneInfo

from fdre.research.experiments.event_study import FilingEvent
from fdre.research.hu5_content_prices import PRICE_SHA256, load_content_prices
from fdre.research.hu5_frozen_cohort import FROZEN_OUTCOME_MAPPING_ID
from fdre.research.hu5_quarterly_returns import (
    _BOOTSTRAPS,
    _SEED,
    RankPair,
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
class ContentReturn(RankPair):
    """Original is negative word count, corrected is negative mean support for harm."""

    churn: float
    v4: float


def _outcomes(scores: list[Disclosure], cache: Path) -> list[ContentReturn]:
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
    windows = quarterly_windows(cache, filings, load_content_prices(cache))
    rows = []
    for score, window in zip(scores, windows, strict=True):
        if window.event.accession_number != score.accession:
            raise ValueError("Risk outcome order changed")
        chain = cohort[score.accession]
        start, end = window.benchmark
        day = window.event.available_at.astimezone(ZoneInfo("America/New_York"))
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


def _metrics(rows: list[ContentReturn]) -> dict[str, float | None]:
    amount, content, delta = rank_correlations(rows)
    returns = [row.excess_return for row in rows]
    return {
        "filings": len(rows),
        "issuers": len({r.cik for r in rows}),
        "amount": amount,
        "content": content,
        "delta": delta,
        "sentence_churn": _spearman([r.churn for r in rows], returns),
        "corrected_v4": _spearman([r.v4 for r in rows], returns),
    }


def content_report(rows: list[ContentReturn]) -> dict[str, object]:
    by_quarter = {q: _metrics([r for r in rows if r.quarter == q]) for q in ("2026Q2", "2026Q3")}
    interval = _issuer_interval(rows)
    decision = _decision(interval, [m["delta"] for m in by_quarter.values()])
    metrics = _metrics(rows)
    between = _spearman([r.original for r in rows], [r.corrected for r in rows])
    return {
        **metrics,
        "by_quarter": by_quarter,
        "first_entry": min(r.start for r in rows),
        "last_exit": max(r.end for r in rows),
        "partial_rank_correlation": _partial_rank(metrics["content"], metrics["amount"], between),
        "issuer_bootstrap": {"draws": _BOOTSTRAPS, "seed": _SEED, "delta_95pct": interval},
        "decision": {"improved": "content", "deteriorated": "amount"}.get(decision, decision),
    }


def evaluate_content(predictions: Path, cache: Path, *, save_pairs: bool) -> dict[str, object]:
    scores, missing, unchanged = load_disclosures(predictions)
    rows = _outcomes(scores, cache)
    report = content_report(rows)
    raw = "".join(json.dumps(asdict(r), sort_keys=True, allow_nan=False) + "\n" for r in rows)
    if save_pairs:
        with (cache / "paired-returns.jsonl").open("x", encoding="utf-8") as output:
            output.write(raw)
    return {
        "study": "hu5-risk-content-v1",
        "window": "SPY 1:63",
        "outcome_mapping_id": FROZEN_OUTCOME_MAPPING_ID,
        "price_sha256": PRICE_SHA256,
        "predictions_sha256": PREDICTIONS_SHA256,
        "paired_rows_sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "missing_section": missing,
        "no_new_sentences": unchanged,
        "added_sentences": sum(s.sentences for s in scores),
        **report,
    }
