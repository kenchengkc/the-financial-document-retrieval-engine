"""Compare a fixed local three-way classifier with both acquisition rules."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from fdre.evals.temporal_entailment import (
    DATA,
    Acquisition,
    Source,
    acquisition_trials,
    load_excerpts,
    written_date,
)
from fdre.research.acquisition_grammar import Arc, Parser, Tree
from fdre.research.temporal_entailment import Passage, Verdict, verify_acquisition

MODEL = "cross-encoder/nli-deberta-v3-small"
REVISION = "fa2804872c3b4bd748f38c0185cc85775361e735"
LABELS = ("contradiction", "entailment", "neutral")
VERDICTS: tuple[Verdict, ...] = ("no", "yes", "unknown")
Probabilities = tuple[float, float, float]
Predictor = Callable[[str, str], Probabilities]


class Prediction(BaseModel):
    deal_id: str
    by: date
    cutoff: datetime
    variant: str
    accessions: list[str]
    input_sha256: str | None
    expected: Verdict
    rule: Verdict
    baseline: Verdict
    probabilities: Probabilities | None
    nli: Verdict


class HybridPrediction(Prediction):
    hybrid: Verdict
    hybrid_citation: str | None
    event_date: date | None
    event_scores: dict[str, Probabilities]
    guarded: Verdict


class RevisedPrediction(HybridPrediction):
    expanded_only: Verdict
    revised: Verdict
    revised_citation: str | None
    revised_date: date | None


class ScopedPrediction(RevisedPrediction):
    scoped: Verdict
    scoped_citation: str | None
    scoped_date: date | None


class PairedPrediction(BaseModel):
    """Head-to-head run. No direct-model or superseded hybrid calls."""

    deal_id: str
    by: date
    cutoff: datetime
    variant: str
    expected: Verdict
    accessions: list[str]
    scoped: Verdict
    scoped_citation: str | None
    scoped_date: date | None


class DirectionPrediction(PairedPrediction):
    direction: Verdict
    direction_citation: str | None
    direction_date: date | None
    event_scores: dict[str, Probabilities]


class GrammarPrediction(PairedPrediction):
    grammar: Verdict
    grammar_citation: str | None
    grammar_date: date | None
    cue: str | None
    event_scores: dict[str, Probabilities]
    trees: dict[str, Tree]


def input_digest(premise: str, hypothesis: str) -> str:
    return hashlib.sha256(json.dumps([premise, hypothesis]).encode()).hexdigest()


def _identities(deals: list[Acquisition], prior: dict[str, Source]) -> set[str]:
    return {
        *(d.id for d in deals),
        *(f"cik:{d.cik}" for d in deals),
        *(name.casefold() for d in deals for name in (d.issuer, d.target)),
        *(s.accession for s in [*deals, *prior.values()]),
    }


def _verdict(scores: Probabilities) -> Verdict:
    if (
        len(scores) != 3
        or not all(0 <= p <= 1 for p in scores)
        or not math.isclose(sum(scores), 1, abs_tol=1e-6)
    ):
        raise ValueError("Invalid NLI probabilities")
    return VERDICTS[scores.index(max(scores))]


def _event_check(
    buyer: str,
    target: str,
    predict: Predictor,
    scores: dict[str, Probabilities],
    *,
    passive: bool = True,
) -> Callable[[str], bool]:
    claim = (
        f"The acquisition of {target} by {buyer} was completed."
        if passive
        else f"{buyer} completed the acquisition of {target}."
    )

    def confirm(masked: str) -> bool:
        premise = f"{buyer}: {masked}"
        probabilities = predict(premise, claim)
        scores[input_digest(premise, claim)] = probabilities
        return _verdict(probabilities) == "yes" and probabilities[1] > probabilities[2]

    return confirm


def _record_parser(parse: Parser, trees: dict[str, Tree]) -> Parser:
    def record(text: str) -> Tree:
        trees[text] = parse(text)
        return trees[text]

    return record


def contrast_predictions(
    path: Path, predict: Predictor, *, parse: Parser | None = None, direction: bool = False
) -> list[dict[str, Any]]:
    """Score both sides of independent fictional pairs, separate from the SEC sample."""
    if parse is not None and direction:
        raise ValueError("Select one comparison")
    return _score_pairs(json.loads(path.read_text()), predict, parse=parse, direction=direction)


def direction_controls(directory: Path, predict: Predictor) -> list[dict[str, Any]]:
    """Change just one word for each real pair of names. Both sentences are synthetic."""
    deals, _ = load_excerpts(directory)
    pairs = []
    for deal in deals:
        prefix = f"Effective October 13, 2023, {deal.target} was acquired"
        pairs.append(
            {
                "buyer": deal.issuer,
                "target": deal.target,
                "positive": f"{prefix} by {deal.issuer}.",
                "negative": f"{prefix} from {deal.issuer}.",
            }
        )
    return _score_pairs(pairs, predict, parse=None, direction=True)


def _score_pairs(
    pairs: list[dict[str, str]], predict: Predictor, *, parse: Parser | None, direction: bool
) -> list[dict[str, Any]]:
    results = []
    cutoff = datetime(2023, 10, 24, tzinfo=UTC)
    for pair in pairs:
        buyer, target = pair["buyer"], pair["target"]
        for side in ("positive", "negative"):
            source = Passage(pair[side], cutoff, None)
            scores: dict[str, Probabilities] = {}
            confirm = _event_check(buyer, target, lru_cache(maxsize=1)(predict), scores)
            row: dict[str, Any] = {"buyer": buyer, "side": side, "event_scores": scores}
            methods: dict[str, Parser | None] = {"revised": None, "scoped": None}
            if direction:
                methods = {"scoped": None, "direction": None}
            elif parse is not None:
                row["trees"] = {}
                methods = {"scoped": None, "grammar": _record_parser(parse, row["trees"])}
            for method, parser in methods.items():
                decision = verify_acquisition(
                    target,
                    date(2023, 10, 13),
                    cutoff,
                    [source],
                    confirm_completion=confirm,
                    expanded=True,
                    scoped_buyer=None if method == "revised" else buyer,
                    parse=parser,
                    check_seller=method == "direction",
                )
                row[method] = decision.verdict
            results.append(row)
    return results


def _with_hybrid(
    row: Prediction,
    issuer: str,
    target: str,
    evidence: tuple[Passage, ...],
    predict: Predictor,
    *,
    revised: bool,
    scoped: bool,
) -> HybridPrediction:
    scores: dict[str, Probabilities] = {}
    confirm = _event_check(issuer, target, predict, scores, passive=False)
    passive = _event_check(issuer, target, predict, scores)

    decision = verify_acquisition(target, row.by, row.cutoff, evidence, confirm_completion=confirm)
    # Remove only the model check to measure what it contributes beyond the filters.
    guarded = verify_acquisition(
        target, row.by, row.cutoff, evidence, confirm_completion=lambda _: True
    )
    original = HybridPrediction(
        **row.model_dump(),
        hybrid=decision.verdict,
        hybrid_citation=decision.citation,
        event_date=decision.event_date,
        event_scores=scores,
        guarded=guarded.verdict,
    )
    if not revised:
        return original
    # Score the revised filters separately from the new event wording.
    expanded = verify_acquisition(
        target, row.by, row.cutoff, evidence, confirm_completion=confirm, expanded=True
    )
    updated = verify_acquisition(
        target, row.by, row.cutoff, evidence, confirm_completion=passive, expanded=True
    )
    revision = RevisedPrediction(
        **original.model_dump(exclude={"event_scores"}),
        event_scores=scores,
        expanded_only=expanded.verdict,
        revised=updated.verdict,
        revised_citation=updated.citation,
        revised_date=updated.event_date,
    )
    if not scoped:
        return revision
    decision = verify_acquisition(
        target,
        row.by,
        row.cutoff,
        evidence,
        confirm_completion=passive,
        scoped_buyer=issuer,
        check_seller=False,
    )
    return ScopedPrediction(
        **revision.model_dump(exclude={"event_scores"}),
        event_scores=scores,
        scoped=decision.verdict,
        scoped_citation=decision.citation,
        scoped_date=decision.event_date,
    )


def _fresh_cohort(
    directory: Path, previous: Sequence[Path]
) -> tuple[list[Acquisition], dict[str, Source]]:
    deals, prior = load_excerpts(directory)
    if {d.split for d in deals} != {"evaluation"}:
        raise ValueError("Expected an evaluation-only cohort")
    identities = _identities(deals, prior)
    for cohort in previous:
        if identities & _identities(*load_excerpts(cohort)):
            raise ValueError("Company, acquisition or filing overlap with a previous cohort")
    return deals, prior


_COHORTS = (
    DATA,
    DATA / "results/temporal-nli-v1",
    DATA / "results/temporal-hybrid-v1",
    DATA / "results/temporal-hybrid-v2",
    DATA / "results/temporal-hybrid-v3",
)


def compare_paired(
    directory: Path, predict: Predictor, parse: Parser | None = None
) -> list[GrammarPrediction | DirectionPrediction]:
    """Compare the frozen clause reader with either grammar or the seller check."""
    previous = _COHORTS if parse is not None else (*_COHORTS, DATA / "results/temporal-hybrid-v4")
    deals, prior = _fresh_cohort(directory, previous)
    if parse is not None:
        parse = lru_cache(maxsize=512)(parse)
    rows: list[GrammarPrediction | DirectionPrediction] = []
    for deal in deals:
        predict_event = lru_cache(maxsize=16)(predict)
        for trial in acquisition_trials(deal, prior.get(deal.id), partnership=True):
            scores: dict[str, Probabilities] = {}
            trees: dict[str, Tree] = {}
            check = _event_check(deal.issuer, deal.target, predict_event, scores)
            args = (deal.target, trial.by, trial.cutoff, trial.evidence)
            current = verify_acquisition(
                *args, confirm_completion=check, scoped_buyer=deal.issuer, check_seller=False
            )
            candidate = verify_acquisition(
                *args,
                confirm_completion=check,
                scoped_buyer=deal.issuer,
                parse=_record_parser(parse, trees) if parse is not None else None,
                check_seller=parse is None,
            )
            common = PairedPrediction(
                deal_id=deal.id,
                by=trial.by,
                cutoff=trial.cutoff,
                variant=trial.variant,
                expected=trial.expected,
                accessions=[p.accession for p in trial.evidence if p.accession],
                scoped=current.verdict,
                scoped_citation=current.citation,
                scoped_date=current.event_date,
            )
            if parse is None:
                rows.append(
                    DirectionPrediction(
                        **common.model_dump(),
                        direction=candidate.verdict,
                        direction_citation=candidate.citation,
                        direction_date=candidate.event_date,
                        event_scores=scores,
                    )
                )
            else:
                rows.append(
                    GrammarPrediction(
                        **common.model_dump(),
                        grammar=candidate.verdict,
                        grammar_citation=candidate.citation,
                        grammar_date=candidate.event_date,
                        cue=candidate.cue,
                        event_scores=scores,
                        trees=trees,
                    )
                )
    return rows


def compare(
    directory: Path,
    predict: Predictor,
    *,
    hybrid: bool = False,
    revised: bool = False,
    scoped: bool = False,
) -> list[Prediction]:
    revised = revised or scoped
    hybrid = hybrid or revised
    # Earlier published experiments must retain their own exclusion sets.
    previous = 4 if scoped else 3 if revised else 2 if hybrid else 1
    deals, prior = _fresh_cohort(directory, _COHORTS[:previous])
    rows = []
    for deal in deals:
        predict_event = lru_cache(maxsize=16)(predict)
        for trial in acquisition_trials(deal, prior.get(deal.id), partnership=hybrid):
            digest = None
            scores = None
            if trial.evidence:
                premise = f"{deal.issuer}: " + " ".join(p.text for p in trial.evidence)
                hypothesis = (
                    f"{deal.issuer} had acquired {deal.target} by {written_date(trial.by)}."
                )
                digest = input_digest(premise, hypothesis)
                scores = predict(premise, hypothesis)
            row = Prediction(
                deal_id=deal.id,
                by=trial.by,
                cutoff=trial.cutoff,
                variant=trial.variant,
                accessions=[p.accession for p in trial.evidence if p.accession],
                input_sha256=digest,
                expected=trial.expected,
                rule=trial.verdict,
                baseline=trial.baseline,
                probabilities=scores,
                nli=_verdict(scores) if scores is not None else "unknown",
            )
            if hybrid:
                row = _with_hybrid(
                    row,
                    deal.issuer,
                    deal.target,
                    trial.evidence,
                    predict_event,
                    revised=revised,
                    scoped=scoped,
                )
            rows.append(row)
    return rows


def summarize(rows: Sequence[Prediction | PairedPrediction]) -> dict[str, Any]:
    by_buyer: dict[str, list[Prediction | PairedPrediction]] = defaultdict(list)
    for row in rows:
        by_buyer[row.deal_id].append(row)
    if not by_buyer:
        raise ValueError("Incomplete evaluation")
    paired = isinstance(rows[0], PairedPrediction)
    direction = isinstance(rows[0], DirectionPrediction)
    hybrid = isinstance(rows[0], HybridPrediction)
    revised = isinstance(rows[0], RevisedPrediction)
    scoped = isinstance(rows[0], ScopedPrediction)
    if any(type(r) is not type(rows[0]) for r in rows):
        raise ValueError("Mixed benchmark versions")
    variants = {"original", "removed", "planned", "paraphrase", "earlier"}
    if hybrid or paired:
        variants.add("partnership")
    for group in by_buyer.values():
        keys = {(r.by, r.cutoff, r.variant) for r in group}
        filing = max(r.cutoff for r in group)
        claims = sorted(
            (r.by, r.expected) for r in group if r.variant == "original" and r.cutoff == filing
        )
        before = min(r.cutoff for r in group)
        required = {(day, filing, variant) for day, _ in claims for variant in variants}
        required.update((day, before, "original") for day, _ in claims)
        if (
            before == filing
            or keys != required
            or len(group) != len(keys)
            or [label for _, label in claims] != ["no", "yes"]
        ):
            raise ValueError("Incomplete or duplicate closing-date trials")

    originals = {
        (r.deal_id, r.by, r.cutoff): i for i, r in enumerate(rows) if r.variant == "original"
    }
    pairs = [
        (originals[r.deal_id, r.by, r.cutoff], i)
        for i, r in enumerate(rows)
        if r.variant != "original"
    ]
    at_filing = [i for i in originals.values() if rows[i].expected != "unknown"]
    issuers = set(by_buyer)
    readers = {"rule": "Text rule", "baseline": "Date only", "nli": "DeBERTa v3 small"}
    if hybrid:
        readers.update(hybrid="Hybrid", guarded="Guards only")
    if revised:
        readers.update(expanded_only="Expanded filters", revised="Revised hybrid")
    if scoped:
        readers["scoped"] = "Clause-aware hybrid"
    if direction:
        readers = {"scoped": "Current hybrid", "direction": "Seller check"}
    elif paired:
        readers = {"scoped": "Current hybrid", "grammar": "Grammar hybrid"}
    winners = {}
    results: dict[str, dict[str, Any]] = {}
    for field, name in readers.items():
        answers = [getattr(r, field) for r in rows]
        correct = [a == r.expected for a, r in zip(answers, rows, strict=True)]
        missed = {rows[i].deal_id for i in at_filing if not correct[i]}
        winners[field] = issuers - missed
        results[field] = {
            "name": name,
            "both_dates": len(winners[field]),
            "at_filing": sum(correct[i] for i in at_filing),
            "correct": sum(correct),
            "paired": sum(correct[a] and correct[b] for a, b in pairs),
            "answered": len(answers) - answers.count("unknown"),
            "wrong": sum(a != "unknown" and not ok for a, ok in zip(answers, correct, strict=True)),
        }
        if hybrid or paired:
            results[field]["partnership"] = sum(
                correct[i] for i, r in enumerate(rows) if r.variant == "partnership"
            )
            results[field]["earlier"] = sum(
                correct[edited]
                for original, edited in pairs
                if rows[edited].variant == "earlier" and rows[original].expected == "yes"
            )

        if revised or paired:
            results[field]["reversals"] = sum(
                answers[a] == "yes" and answers[b] == "no"
                for a, b in pairs
                if rows[b].variant == "earlier" and rows[a].expected == "yes"
            )

        if scoped or paired:
            results[field]["early_answers"] = sum(
                a != "unknown" and r.variant == "original" and r.expected == "unknown"
                for a, r in zip(answers, rows, strict=True)
            )

    # Exact paired test. Count each buyer once regardless of the number of edits.
    challenger, reference = ("hybrid" if hybrid else "rule"), "nli"
    if revised:
        challenger, reference = "revised", "hybrid"
    if scoped:
        challenger, reference = "scoped", "revised"
    if paired:
        challenger, reference = ("direction" if direction else "grammar"), "scoped"
    wins = len(winners[challenger] - winners[reference])
    losses = len(winners[reference] - winners[challenger])
    n = wins + losses
    tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
    diagnostics = {}
    if hybrid:
        diagnostics["guards_only"] = results.pop("guarded")
    if revised:
        diagnostics["expanded_only"] = results.pop("expanded_only")
    return {
        "issuers": len(issuers),
        "total": len(rows),
        "pairs": len(pairs),
        "methods": list(results.values()),
        **diagnostics,
        f"{challenger}_only": wins,
        f"{reference}_only": losses,
        "p_value": min(1.0, 2 * tail / 2**n),
    }


def local_parser() -> Parser:
    """Only the optional grammar experiment loads the local English parser."""
    import spacy

    nlp = spacy.load("en_core_web_sm", exclude=["ner", "tagger", "attribute_ruler", "lemmatizer"])
    if spacy.__version__ != "3.8.21" or nlp.meta["version"] != "3.8.0":
        raise ValueError("Unexpected parser version")

    def parse(text: str) -> Tree:
        return tuple(Arc(t.text, t.dep_, t.head.i) for t in nlp(text))

    return parse


def local_predictor() -> Predictor:
    """Load only the pinned local snapshot. These packages are optional outside the run."""
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    path = Path(snapshot_download(MODEL, revision=REVISION, local_files_only=True))
    with (path / "model.safetensors").open("rb") as weights:
        digest = hashlib.file_digest(weights, "sha256").hexdigest()
    if digest != "ebc79588dd73ccfb6a3f6078519cfbf512c5305384c5ea1845bc71cd32216e86":
        raise ValueError("Unexpected model weights")
    torch.set_num_threads(1)
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        path, local_files_only=True, use_safetensors=True
    ).eval()
    if model.config.id2label != dict(enumerate(LABELS)):
        raise ValueError("Unexpected NLI label order")

    def predict(premise: str, hypothesis: str) -> Probabilities:
        inputs = tokenizer(premise, hypothesis, return_tensors="pt", truncation=False)
        if inputs.input_ids.shape[1] > model.config.max_position_embeddings:
            raise ValueError("Input exceeds the model context")
        with torch.inference_mode():
            no, yes, neutral = model(**inputs).logits[0].softmax(dim=-1).tolist()
        return no, yes, neutral

    return predict
