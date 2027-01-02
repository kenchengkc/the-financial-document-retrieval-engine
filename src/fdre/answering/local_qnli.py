"""Offline CPU inference for cross-encoder/qnli-electra-base."""

import hashlib
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from fdre.answering.relevance import Decision, RelevanceCheck, assess

REVISION = "c7dea87c98b2269a935686c31336e97e837cbbeb"
_FILES = {
    "config.json": "a5589b5e14c631ac3536e122b5327dc1a1e559633e02ef1b10748d15be08484d",
    "model.safetensors": "40ad4b33060068ccbcf22706e43a50df4d4f3e669b676a1caab51de0a15c0085",
    "special_tokens_map.json": "3c3507f36dff57bce437223db3b3081d1e2b52ec3e56ee55438193ecb2c94dd6",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "tokenizer_config.json": "35c01761fc8f8e1c26725bb9808fbd406279a59e38cba8f57c74e6684b54ab3a",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}

_BASIS_POINTS = re.compile(
    r"(?<![\w.,/+-])([+-]?(?:\d{1,3}(?:,\d{3}){1,3}|\d{1,12})(?:\.\d{1,12})?)"
    r"([- ])basis[- ]points?\b",
    re.I,
)
_SHARED_UNIT = re.compile(r"\d(?:\s+|\s*(?:and|or|to|through|[-±\u2212\u2013\u2014/,])\s*)$", re.I)


def _percentage_points(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if _SHARED_UNIT.search(text, 0, match.start()):
            return match[0]
        value = Decimal(match[1].replace(",", "")).scaleb(-2).normalize()
        unit = "point" if match[2] == "-" or abs(value) == 1 else "points"
        number = f"{value:+f}" if match[1].startswith("+") else f"{value:f}"
        return match[2].join((number, "percentage", unit))

    return _BASIS_POINTS.sub(replace, text)


def _check(question: str, answer: str, score: Callable[[str, str], float | None]) -> Decision:
    decision = assess(question, answer, score(question, answer))
    if decision is Decision.UNLIKELY_ANSWER:
        # Retry an equivalent absolute rate. Never reinterpret a relative percent change.
        alternate = _percentage_points(question), _percentage_points(answer)
        if alternate != (question, answer):
            return assess(question, answer, score(*alternate))
    return decision


def local_relevance(directory: Path) -> RelevanceCheck:
    """Load the pinned model once. Never truncate the question or take a partial answer."""
    for name, expected in _FILES.items():
        path = directory / name
        if not path.is_file():
            raise ValueError(f"missing {name} from QNLI snapshot {REVISION}")
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError(f"unexpected {name} in QNLI snapshot {REVISION}")

    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        directory, local_files_only=True, use_safetensors=True
    ).eval()

    def score(question: str, answer: str) -> float | None:
        inputs = tokenizer(question, answer, return_tensors="pt", truncation=False, verbose=False)
        if inputs.input_ids.shape[1] > model.config.max_position_embeddings:
            return None
        with torch.inference_mode():
            return float(model(**inputs).logits.item())

    def check(question: str, answer: str) -> Decision:
        return _check(question, answer, score)

    return check
