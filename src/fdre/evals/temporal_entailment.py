"""Offline acquisition pilot. Only the evaluator sees the annotated event dates."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from fdre.research.temporal_entailment import EASTERN, MONTHS, Passage, Verdict, verify_acquisition

DATA = Path("data/evals")
DAY = timedelta(days=1)


def written_date(day: date) -> str:
    return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1)
    accession: str = Field(pattern=r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$")
    form: Literal["10-K", "10-Q"]
    url: str
    available_at: AwareDatetime
    text: str = Field(min_length=1)

    @property
    def cik(self) -> int:
        return int(self.url.split("/")[-3])

    @model_validator(mode="after")
    def check_filing(self) -> Self:
        accession = self.accession.replace("-", "")
        if not re.fullmatch(
            rf"https://www\.sec\.gov/Archives/edgar/data/[0-9]+/{accession}/[\w.-]+\.html?",
            self.url,
        ):
            raise ValueError("SEC primary document URL must match accession")
        return self

    def passage(self) -> Passage:
        return Passage(self.text, self.available_at, self.accession)


class Acquisition(Source):
    issuer: str = Field(min_length=1)
    target: str = Field(min_length=1)
    completed_on: date
    split: Literal["calibration", "evaluation"]

    @model_validator(mode="after")
    def check_event(self) -> Self:
        if self.completed_on > self.available_at.astimezone(EASTERN).date():
            raise ValueError("Close cannot postdate disclosure")
        if self.text.count(written_date(self.completed_on)) != 1:
            raise ValueError("Expected exactly one instance of the annotated date")
        if self.target.casefold() not in self.text.casefold():
            raise ValueError("Missing acquisition target")
        return self


def load_excerpts(directory: Path) -> tuple[list[Acquisition], dict[str, Source]]:
    deals = TypeAdapter(list[Acquisition]).validate_json(
        (directory / "temporal_acquisitions.json").read_bytes()
    )
    pending = TypeAdapter(list[Source]).validate_json(
        (directory / "temporal_pending.json").read_bytes()
    )
    by_id = {d.id: d for d in deals}
    if (
        len(by_id) != len(deals)
        or len({d.cik for d in deals}) != len(deals)
        or len({d.issuer.casefold() for d in deals}) != len(deals)
    ):
        raise ValueError("Deal IDs and issuers must be unique across both splits")
    if len({p.accession for p in [*deals, *pending]}) != len(deals) + len(pending):
        raise ValueError("Duplicate accession")
    prior: dict[str, Source] = {}
    for source in pending:
        deal = by_id.get(source.id)
        if not deal or source.cik != deal.cik or source.id in prior:
            raise ValueError("Expected one matching issuer for each pending disclosure")
        if source.available_at.astimezone(EASTERN).date() >= deal.completed_on:
            raise ValueError("Pending disclosure must predate the closing day")
        prior[source.id] = source
    return deals, prior


class Trial(BaseModel):
    by: date
    cutoff: datetime
    variant: str
    expected: Verdict
    verdict: Verdict
    baseline: Verdict
    cue: str | None
    citation: str | None
    reason: str
    edited_text: str | None
    confidence: float | None = None
    evidence: tuple[Passage, ...] = Field(default=(), exclude=True)

    @property
    def correct(self) -> bool:
        return self.verdict == self.expected


def acquisition_trials(
    deal: Acquisition, prior: Source | None, *, partnership: bool = False
) -> list[Trial]:
    close = deal.completed_on
    filed = deal.available_at
    original = deal.passage()
    earlier_disclosure = prior.passage() if prior else None
    day = written_date(close)
    earlier = deal.text.replace(day, written_date(close - DAY))
    planned = f"{deal.issuer} expected to complete its acquisition of {deal.target} on {day}."
    paraphrase = f"The acquisition of {deal.target} by {deal.issuer} closed on {day}."
    trials = []
    for by in (close - DAY, close):
        answer: Verdict = "yes" if by >= close else "no"
        cases: list[tuple[str, datetime, Passage | None, Verdict]] = [
            ("original", filed - timedelta(seconds=1), original, "unknown"),
            ("original", filed, original, answer),
            ("removed", filed, None, "unknown"),
            ("planned", filed, Passage(planned, filed, None), "unknown"),
            ("paraphrase", filed, Passage(paraphrase, filed, None), answer),
            ("earlier", filed, Passage(earlier, filed, None), "yes"),
        ]
        if partnership:
            unrelated = (
                f"On {day}, {deal.issuer} and {deal.target} "
                "expanded their distribution partnership."
            )
            cases.append(("partnership", filed, Passage(unrelated, filed, None), "unknown"))
        for variant, cutoff, current, expected in cases:
            evidence = tuple(
                p for p in (earlier_disclosure, current) if p and p.available_at <= cutoff
            )
            decision = verify_acquisition(deal.target, by, cutoff, evidence)
            baseline = verify_acquisition(deal.target, by, cutoff, evidence, date_only=True)
            trials.append(
                Trial(
                    by=by,
                    cutoff=cutoff,
                    variant=variant,
                    expected=expected,
                    verdict=decision.verdict,
                    baseline=baseline.verdict,
                    cue=decision.cue,
                    citation=decision.citation,
                    reason=decision.reason,
                    evidence=evidence,
                    edited_text=current.text if current and current.accession is None else None,
                )
            )
    return trials


def _calibrate(groups: list[list[Trial]]) -> dict[str, dict[str, float]]:
    """Each calibration issuer contributes one vote per cue on unedited trials."""
    votes: dict[str, list[float]] = defaultdict(list)
    for group in groups:
        outcomes: dict[str, list[bool]] = defaultdict(list)
        for trial in group:
            if trial.variant == "original" and trial.cue:
                outcomes[trial.cue].append(trial.correct)
        for cue, correct in outcomes.items():
            votes[cue].append(mean(correct))
    return {
        cue: {"issuers": len(values), "confidence": (sum(values) + 1) / (len(values) + 2)}
        for cue, values in sorted(votes.items())
    }


def _metrics(groups: list[list[Trial]]) -> dict[str, Any]:
    trials = [trial for group in groups for trial in group]
    pairs = []
    for group in groups:
        originals = {(t.by, t.cutoff): t for t in group if t.variant == "original"}
        for t in group:
            if t.variant != "original":
                pairs.append((originals[t.by, t.cutoff], t))
    scored = [(t.confidence, t.correct) for t in trials if t.confidence is not None]
    curve = []
    for i in range(101):
        answers = [correct for score, correct in scored if score >= i / 100]
        curve.append(
            {"threshold": i / 100, "answered": len(answers), "errors": answers.count(False)}
        )
    return {
        "total": len(trials),
        "accuracy": mean(t.correct for t in trials),
        "baseline_accuracy": mean(t.expected == t.baseline for t in trials),
        "pair_accuracy": mean(a.correct and b.correct for a, b in pairs),
        "baseline_pair_accuracy": mean(
            a.expected == a.baseline and b.expected == b.baseline for a, b in pairs
        ),
        "brier": mean((score - correct) ** 2 for score, correct in scored) if scored else None,
        "risk_curve": curve,
    }


def build_report(directory: Path = DATA) -> dict[str, Any]:
    deals, prior = load_excerpts(directory)
    if {d.split for d in deals} != {"calibration", "evaluation"}:
        raise ValueError("Both splits are required")
    sources = [d.model_dump(mode="json") for d in [*deals, *prior.values()]]
    canonical = json.dumps(sources, sort_keys=True, separators=(",", ":"))
    calibration = [
        acquisition_trials(d, prior.get(d.id)) for d in deals if d.split == "calibration"
    ]
    rates = _calibrate(calibration)
    groups = []
    examples = []
    for deal in deals:
        if deal.split != "evaluation":
            continue
        previous = prior.get(deal.id)
        trials = acquisition_trials(deal, previous)
        for trial in trials:
            if trial.cue in rates:
                trial.confidence = rates[trial.cue]["confidence"]
        groups.append(trials)
        excerpts = [previous, deal] if previous else [deal]
        serialized = [t.model_dump(mode="json") for t in trials]
        examples.append(
            {
                "id": deal.id,
                "issuer": deal.issuer,
                "target": deal.target,
                "dates": sorted({t["by"] for t in serialized}),
                "cutoffs": sorted({t["cutoff"] for t in serialized}),
                "sources": [
                    s.model_dump(
                        mode="json", include={"accession", "form", "url", "available_at", "text"}
                    )
                    for s in excerpts
                ],
                "trials": serialized,
            }
        )
    return {
        "version": "1",
        "digest": hashlib.sha256(canonical.encode()).hexdigest(),
        "calibration_issuers": len(calibration),
        "evaluation_issuers": len(groups),
        "calibration": rates,
        **_metrics(groups),
        "deals": examples,
    }
