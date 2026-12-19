"""Compare a fixed local three-way classifier with both acquisition rules."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime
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
from fdre.research.temporal_entailment import Verdict

MODEL = "cross-encoder/nli-deberta-v3-small"
REVISION = "fa2804872c3b4bd748f38c0185cc85775361e735"
LABELS = ("contradiction", "entailment", "neutral")
VERDICTS: tuple[Verdict, ...] = ("no", "yes", "unknown")
Probabilities = tuple[float, float, float]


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


def compare(directory: Path, predict: Callable[[str, str], Probabilities]) -> list[Prediction]:
    deals, prior = load_excerpts(directory)
    if {d.split for d in deals} != {"evaluation"}:
        raise ValueError("Expected an evaluation-only cohort")
    if _identities(deals, prior) & _identities(*load_excerpts(DATA)):
        raise ValueError("Company, acquisition or filing overlap with the original pilot")

    rows = []
    for deal in deals:
        for trial in acquisition_trials(deal, prior.get(deal.id)):
            digest = None
            scores = None
            if trial.evidence:
                premise = f"{deal.issuer}: " + " ".join(p.text for p in trial.evidence)
                hypothesis = (
                    f"{deal.issuer} had acquired {deal.target} by {written_date(trial.by)}."
                )
                pair = json.dumps([premise, hypothesis]).encode()
                digest = hashlib.sha256(pair).hexdigest()
                scores = predict(premise, hypothesis)
            rows.append(
                Prediction(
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
            )
    return rows


def summarize(rows: list[Prediction]) -> dict[str, Any]:
    by_buyer: dict[str, list[Prediction]] = defaultdict(list)
    for row in rows:
        by_buyer[row.deal_id].append(row)
    if not by_buyer:
        raise ValueError("Incomplete evaluation")
    for group in by_buyer.values():
        keys = {(r.by, r.cutoff, r.variant) for r in group}
        filing = max(r.cutoff for r in group)
        claims = sorted(
            (r.by, r.expected) for r in group if r.variant == "original" and r.cutoff == filing
        )
        if len(group) != 12 or len(keys) != 12 or [label for _, label in claims] != ["no", "yes"]:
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
    winners = {}
    methods = []
    for field, name in (
        ("rule", "Text rule"),
        ("baseline", "Date only"),
        ("nli", "DeBERTa v3 small"),
    ):
        answers = [getattr(r, field) for r in rows]
        correct = [a == r.expected for a, r in zip(answers, rows, strict=True)]
        missed = {rows[i].deal_id for i in at_filing if not correct[i]}
        winners[field] = issuers - missed
        methods.append(
            {
                "name": name,
                "both_dates": len(winners[field]),
                "at_filing": sum(correct[i] for i in at_filing),
                "correct": sum(correct),
                "paired": sum(correct[a] and correct[b] for a, b in pairs),
                "answered": len(answers) - answers.count("unknown"),
                "wrong": sum(
                    a != "unknown" and not ok for a, ok in zip(answers, correct, strict=True)
                ),
            }
        )

    # Exact paired test. Count each buyer once regardless of the number of edits.
    rule_only = len(winners["rule"] - winners["nli"])
    nli_only = len(winners["nli"] - winners["rule"])
    n = rule_only + nli_only
    tail = sum(math.comb(n, i) for i in range(min(rule_only, nli_only) + 1))
    return {
        "issuers": len(issuers),
        "total": len(rows),
        "pairs": len(pairs),
        "methods": methods,
        "rule_only": rule_only,
        "nli_only": nli_only,
        "p_value": min(1.0, 2 * tail / 2**n),
    }


def local_predictor() -> Callable[[str, str], Probabilities]:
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
