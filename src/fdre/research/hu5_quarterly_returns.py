"""Offline paired test of the frozen v3 and v4 quarterly risk scores."""

import hashlib
import json
import random
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from statistics import quantiles
from zoneinfo import ZoneInfo

from fdre.research.experiments.event_study import (
    EventStudyConfig,
    EventWindow,
    FilingEvent,
    MarketBar,
    validate_event_inputs,
)
from fdre.research.experiments.walk_forward import market_data_version
from fdre.research.hu5_filing_snapshot import FrozenHU5Filing
from fdre.research.hu5_frozen_cohort import FROZEN_OUTCOME_MAPPING_ID
from fdre.research.hu5_multiclass import (
    HU5EventOutcomeMapping,
    HU5MultiClassWindowEndpoints,
    HU5OutcomeComponent,
    resolve_hu5_endpoints,
)
from fdre.research.hu5_quarterly import QuarterlyChain, replay_hu5_risk_scores
from fdre.research.market_data import _parse_tiingo
from fdre.research.signals.study import _spearman

# docs/research/historical-universe/quarterly-returns-protocol.md
_TEST_START = date(2025, 7, 1)
_TEST_END = date(2026, 3, 31)
_MARKET_ZONE = ZoneInfo("America/New_York")
_ACCESSIONS = "a56812dbd461125b09559e49da1432ed5b4e5291a6820fbf34972b5be53c146b"
_LINEAGE = "d45be77f7e65b46a5c95a51e939a3659d677de81f65da03e83443d6bbafc1bf8"
_CALENDAR = "da793f68be300c13676d5bc6aae381b7683c15143b7c23d3ec4b01717ff985a8"
_PRICES = "8d66796ff0a3a30caa09173393605fbc3a956223568379e4c189e09a6e301a80"
_BOOTSTRAPS = 2000
_SEED = 17


@dataclass(frozen=True)
class ScorePair:
    original: QuarterlyChain
    corrected: QuarterlyChain
    event: FilingEvent

    @property
    def current(self) -> FrozenHU5Filing:
        return self.original.current


def paired_scores() -> list[ScorePair]:
    original = replay_hu5_risk_scores(baseline=True)
    corrected = replay_hu5_risk_scores()
    if (original.snapshot_id, corrected.snapshot_id) != ("2f29096581a886e6", "322c7f4e900f6251"):
        raise ValueError("Quarterly panel snapshots changed")
    validate_event_inputs(original.events)
    if [(e.accession_number, e.available_at) for e in original.events] != [
        (e.accession_number, e.available_at) for e in corrected.events
    ]:
        raise ValueError("Filing event dates changed")
    before = {q.current.accession_number: q for q in original.quarterly}
    after = {q.current.accession_number: q for q in corrected.quarterly}
    if before.keys() != after.keys() or len(before) != 690:
        raise ValueError("Quarterly filing coverage changed")
    events = {e.accession_number: e for e in corrected.events}
    pairs = []
    test = []
    for accession, old in sorted(before.items()):
        new = after[accession]
        event = events[accession]
        if (
            old.current != new.current
            or old.prior != new.prior
            or old.current_churn != new.current_churn
            or old.current.available_at != event.available_at
            or (old.earlier != new.earlier) != old.prior_outside
            or (not old.prior_outside and old.score != new.score)
        ):
            raise ValueError(f"Unpaired quarterly scores for {accession}")
        day = event.available_at.astimezone(_MARKET_ZONE).date()
        if date(2025, 1, 1) <= day <= _TEST_END:
            pairs.append(ScorePair(old, new, event))
            if day >= _TEST_START:
                test.append(accession)
    if len(pairs) != 415 or hashlib.sha256("\n".join(test).encode()).hexdigest() != _ACCESSIONS:
        raise ValueError("Quarterly time split changed")
    return pairs


def _load_mapping(cache: Path) -> dict[str, HU5EventOutcomeMapping]:
    raw = (cache / "mapping.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != _LINEAGE:
        raise ValueError("HU-5 event lineage changed")
    payload = json.loads(raw)
    if payload["outcome_mapping_id"] != FROZEN_OUTCOME_MAPPING_ID:
        raise ValueError("Unexpected HU-5 outcome mapping")
    mappings = {}
    for row in payload["outcome_mappings"]:
        components = tuple(HU5OutcomeComponent(**c) for c in row.pop("components"))
        mappings[row["accession_number"]] = HU5EventOutcomeMapping(**row, components=components)
    return mappings


def _load_prices(cache: Path) -> list[MarketBar]:
    bars: list[MarketBar] = []
    for path in sorted(cache.glob("tiingo_*.json")):
        provider = path.name.split("_")[1]
        # The provider keys the continuous BK history under its May 2026 name.
        ticker = "BK" if provider == "BNY" else provider
        prices = _parse_tiingo(ticker, json.loads(path.read_bytes()))
        bars.extend(b for b in prices if date(2025, 1, 2) <= b.date <= date(2026, 7, 10))
    sessions = sorted(b.date.isoformat() for b in bars if b.ticker == "SPY")
    if hashlib.sha256("\n".join(sessions).encode()).hexdigest() != _CALENDAR:
        raise ValueError("Incomplete or changed SPY session calendar")
    if market_data_version(bars) != _PRICES:
        raise ValueError("Adjusted prices differ from the frozen quarterly inputs")
    return bars


def _resolve_windows(
    events: list[FilingEvent],
    bars: list[MarketBar],
    mappings: dict[str, HU5EventOutcomeMapping],
) -> list[HU5MultiClassWindowEndpoints]:
    validate_event_inputs(events)
    config = EventStudyConfig(benchmark_ticker="SPY", windows=[EventWindow(start=1, end=63)])
    return resolve_hu5_endpoints(events, bars, config, mappings)


@dataclass(frozen=True)
class RankPair(ABC):
    accession: str
    cik: str
    available_at: str
    start: str
    end: str
    original: float
    corrected: float

    @property
    @abstractmethod
    def outcome(self) -> float:
        """Realized value being ranked by both predictions."""

    @property
    def quarter(self) -> str:
        day = date.fromisoformat(self.available_at[:10])
        return f"{day.year}Q{(day.month + 2) // 3}"


@dataclass(frozen=True)
class ReturnPair(RankPair):
    excess_return: float

    @property
    def outcome(self) -> float:
        return self.excess_return


@dataclass(frozen=True)
class PairedReturn(ReturnPair):
    prior: str
    original_source: str
    corrected_source: str


def quarterly_windows(
    cache: Path,
    filings: list[tuple[FrozenHU5Filing, FilingEvent]],
    bars: list[MarketBar],
) -> list[HU5MultiClassWindowEndpoints]:
    mappings = _load_mapping(cache)
    events = []
    for filing, event in filings:
        mapping = mappings[filing.accession_number]
        if (
            mapping.cik != filing.cik
            or mapping.as_of != filing.available_at.date().isoformat()
            or event.accession_number != filing.accession_number
            or event.available_at != filing.available_at
        ):
            raise ValueError(f"Incorrect issuer or mapping date for {filing.accession_number}")
        events.append(event.model_copy(update={"ticker": mapping.observation_ticker}))
    return _resolve_windows(events, bars, mappings)


def paired_returns(cache: Path) -> list[PairedReturn]:
    pairs = paired_scores()
    windows = quarterly_windows(cache, [(p.current, p.event) for p in pairs], _load_prices(cache))
    rows = []
    for pair, window in zip(pairs, windows, strict=True):
        if window.event.accession_number != pair.current.accession_number:
            raise ValueError("Quarterly return order changed")
        start, end = window.benchmark
        rows.append(
            PairedReturn(
                accession=pair.current.accession_number,
                cik=pair.current.cik,
                available_at=pair.current.available_at.astimezone(_MARKET_ZONE).isoformat(),
                prior=pair.original.prior.accession_number,
                original_source=pair.original.earlier.accession_number,
                corrected_source=pair.corrected.earlier.accession_number,
                start=start.date.isoformat(),
                end=end.date.isoformat(),
                original=pair.original.score,
                corrected=pair.corrected.score,
                excess_return=window.to_return().abnormal_return,
            )
        )
    return rows


@dataclass(frozen=True)
class Comparison:
    filings: int
    issuers: int
    replacements: int
    scores_changed: int
    original: float | None
    corrected: float | None
    delta: float | None


def rank_correlations(
    rows: Sequence[RankPair],
) -> tuple[float | None, float | None, float | None]:
    outcomes = [r.outcome for r in rows]
    old = _spearman([r.original for r in rows], outcomes)
    new = _spearman([r.corrected for r in rows], outcomes)
    return old, new, None if old is None or new is None else new - old


def _compare(rows: list[PairedReturn]) -> Comparison:
    return Comparison(
        len(rows),
        len({r.cik for r in rows}),
        sum(r.original_source != r.corrected_source for r in rows),
        sum(r.original != r.corrected for r in rows),
        *rank_correlations(rows),
    )


def _issuer_interval(rows: Sequence[RankPair]) -> tuple[float, float]:
    groups: dict[str, list[RankPair]] = defaultdict(list)
    for row in rows:
        groups[row.cik].append(row)
    issuers = sorted(groups)
    rng = random.Random(_SEED)
    changes = []
    for _ in range(_BOOTSTRAPS):
        sample = rng.choices(issuers, k=len(issuers))
        _, _, delta = rank_correlations([row for cik in sample for row in groups[cik]])
        if delta is None:
            raise ValueError("Undefined rank correlation in issuer sample")
        changes.append(delta)
    cuts = quantiles(changes, n=40, method="inclusive")
    return cuts[0], cuts[-1]


def _decision(interval: tuple[float, float], omitted: list[float | None]) -> str:
    if interval[0] > 0 and all(d is not None and d > 0 for d in omitted):
        return "improved"
    if interval[1] < 0 and all(d is not None and d < 0 for d in omitted):
        return "deteriorated"
    return "inconclusive"


def quarterly_report(rows: list[PairedReturn]) -> dict[str, object]:
    test = [r for r in rows if _TEST_START <= date.fromisoformat(r.available_at[:10]) <= _TEST_END]
    earlier = [r for r in rows if r.available_at[:10] < _TEST_START.isoformat()]
    if len(test) + len(earlier) != len(rows):
        raise ValueError("Unexpected outcomes after the test period")
    quarters = sorted({r.quarter for r in test})
    omitted = {q: _compare([r for r in test if r.quarter != q]).delta for q in quarters}
    interval = _issuer_interval(test)
    return {
        "study": "hu5-quarterly-returns-v1",
        "outcome_mapping_id": FROZEN_OUTCOME_MAPPING_ID,
        "market_data_version": _PRICES,
        "window": "SPY 1:63",
        "first_entry": min(r.start for r in test),
        "last_exit": max(r.end for r in test),
        "test": asdict(_compare(test)),
        "issuer_bootstrap": {"draws": _BOOTSTRAPS, "seed": _SEED, "delta_95pct": interval},
        "delta_omitting_quarter": omitted,
        "decision": _decision(interval, list(omitted.values())),
        "by_quarter": {q: asdict(_compare([r for r in test if r.quarter == q])) for q in quarters},
        "replaced_sources": asdict(
            _compare([r for r in test if r.original_source != r.corrected_source])
        ),
        "earlier_context": asdict(_compare(earlier)),
    }
