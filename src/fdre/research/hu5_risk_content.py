"""Compare the content and size of new Item 1A disclosures without using returns."""

import hashlib
import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

from fdre.parsing.html_filing_parser import HtmlFilingParser
from fdre.research.hu5_quarterly import QuarterlyChain, replay_hu5_risk_scores

HYPOTHESIS = "The company has already suffered harm to its business or financial results."
ACCESSIONS_SHA256 = "4b07a883fb4fea2bc1de20e4ce423821ab218fb9c55f6c46ef2268f9c3bf9370"
Predictor = Callable[[str, str], tuple[float, float, float]]
_HEADING = re.compile(r"item\s+1a\b[.:\s-]*risk factors?\W*", re.I)
_REFERENCE = re.compile(
    r"\b(?:10[- ]?[kq]|item 1\s*a|risk factors|annual report|quarterly report|"
    r"no (?:material |significant )?changes?|incorporated by reference|part [i12]+)\b",
    re.I,
)
_MARKET = ZoneInfo("America/New_York")


def reserved_filings() -> dict[str, QuarterlyChain]:
    replay = replay_hu5_risk_scores()
    reserved = {
        row.current.accession_number: row
        for row in replay.quarterly
        if date(2026, 4, 1)
        <= row.current.available_at.astimezone(_MARKET).date()
        <= date(2026, 9, 1)
    }
    if replay.snapshot_id != "322c7f4e900f6251" or len(reserved) != 275:
        raise ValueError("Reserved quarterly cohort changed")
    return reserved


def read_section(sources: Path, digest: str) -> str:
    raw = (sources / digest).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Filing hash mismatch for {digest}")
    body = []
    found = False
    active = False
    for element in HtmlFilingParser().parse(raw):
        text = " ".join((element.text or "").split())
        if element.element_type == "section_header":
            active = bool(_HEADING.fullmatch(text))
            if active and found:
                return ""
            found = found or active
        elif active and element.element_type == "text":
            if not text.isdecimal() and text.casefold() != "table of contents":
                body.append(text)
    return " ".join(body)


def _sentences(section: str) -> dict[tuple[str, ...], str]:
    sentences: dict[tuple[str, ...], str] = {}
    for paragraph in re.split(r"\s*[•●▪]\s*", section):
        for sentence in re.split(r"(?<!\b[A-Z]\.[A-Z]\.)(?<=[.!?])\s+(?=[A-Z])", paragraph):
            words = tuple(re.findall("[a-z]+", sentence.lower()))
            if (
                sentence[:1].isupper()
                and 8 <= len(words) <= 160
                and re.search(r'[.!?][”"]?$', sentence)
                and not _REFERENCE.search(sentence)
            ):
                sentences.setdefault(words, sentence)
    return sentences


@dataclass(frozen=True)
class Additions:
    sentences: tuple[str, ...]
    words: int
    churn: float


def added_sentences(current: str, prior: str) -> Additions:
    now, before = _sentences(current), _sentences(prior)
    added = [key for key in now if key not in before]
    return Additions(
        sentences=tuple(now[key] for key in added),
        words=sum(map(len, added)),
        churn=len(now.keys() ^ before.keys()) / max(1, len(now) + len(before)),
    )


def score_additions(change: Additions, predict: Predictor) -> float:
    support = []
    for sentence in change.sentences:
        probabilities = predict(sentence, HYPOTHESIS)
        if not all(0 <= p <= 1 for p in probabilities) or not math.isclose(
            sum(probabilities), 1, abs_tol=1e-6
        ):
            raise ValueError("Invalid NLI probabilities")
        support.append(probabilities[1])
    return -mean(support)


@dataclass(frozen=True)
class Disclosure:
    accession: str
    prior: str
    sentences_sha256: str
    sentences: int
    words: int
    churn: float
    content: float


def check_sample(accessions: list[str]) -> None:
    digest = hashlib.sha256("\n".join(sorted(accessions)).encode()).hexdigest()
    if digest != ACCESSIONS_SHA256:
        raise ValueError("Risk content sample differs from the frozen protocol")


def prepare_disclosures(sources: Path, predict: Predictor) -> tuple[list[Disclosure], int, int]:
    """Prepare predictions independently of the market cache."""
    scores = []
    missing = unchanged = 0
    for accession, row in sorted(reserved_filings().items()):
        current = read_section(sources, row.current.sha256_hash)
        prior = read_section(sources, row.prior.sha256_hash)
        if not current or not prior:
            missing += 1
            continue
        change = added_sentences(current, prior)
        if not change.sentences:
            unchanged += 1
            continue
        scores.append(
            Disclosure(
                accession=accession,
                prior=row.prior.accession_number,
                sentences_sha256=hashlib.sha256(json.dumps(change.sentences).encode()).hexdigest(),
                sentences=len(change.sentences),
                words=change.words,
                churn=change.churn,
                content=score_additions(change, predict),
            )
        )
    check_sample([row.accession for row in scores])
    return scores, missing, unchanged
