"""Blind claim support and answer relevance separately, then restore trace bindings."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

_Text = Annotated[str, Field(pattern=r"\S")]
_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def _case(**content: Any) -> dict[str, Any]:
    data = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return {"review_id": sha256(data.encode()).hexdigest(), **content}


class _Input(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Citation(_Input):
    id: _Text
    revision: int = Field(ge=0, lt=2**64)
    text: _Text
    ticker: str | None
    company_name: str | None = None
    accession_number: str | None
    filing_date: str | None
    section: str | None


class _Claim(_Input):
    sha256: _Digest
    text: _Text
    citations: list[_Citation] = Field(min_length=1)

    @model_validator(mode="after")
    def check_binding(self) -> Self:
        if sha256(self.text.encode()).hexdigest() != self.sha256:
            raise ValueError("claim text does not match its digest")
        if len({ref.id for ref in self.citations}) != len(self.citations):
            raise ValueError("duplicate citation in a claim")
        return self

    def blind(self, question: str) -> dict[str, Any]:
        return _case(question=question, **self.model_dump(exclude={"sha256"}, exclude_unset=True))


class _Review(_Input):
    query_id: _Text
    trace_id: _Text
    question: _Text
    abstention_reason: _Text | None
    claims: list[_Claim]
    answer_text: _Text | None = None
    answer_sha256: _Digest | None = None

    @model_validator(mode="after")
    def check_answer(self) -> Self:
        if self.model_fields_set.intersection({"answer_text", "answer_sha256"}):
            if not self.claims or self.answer_text is None:
                raise ValueError("expected an emitted answer")
            if sha256(self.answer_text.encode()).hexdigest() != self.answer_sha256:
                raise ValueError("answer text does not match its digest")
        return self

    def blind_answer(self) -> dict[str, Any]:
        if self.answer_text is None:
            raise ValueError("answer relevance requires a new capture with the exact answer text")
        return _case(question=self.question, answer=self.answer_text)


class _Verdict(_Input):
    review_id: _Digest
    verdict: Literal["supported", "unsupported", "unclear"]


class _Relevance(_Input):
    review_id: _Digest
    verdict: Literal["responsive", "nonresponsive", "unclear"]


_Row = TypeVar("_Row", bound=_Input)


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate JSON key")
    return result


def _rows(path: Path, kind: type[_Row]) -> Iterator[_Row]:
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            try:
                yield kind.model_validate(json.loads(line.decode(), object_pairs_hook=_unique))
            except (ValueError, RecursionError):
                # Validation errors may include private claims and source excerpts.
                raise ValueError(f"{path}:{number}: invalid review record") from None


def _capture(path: Path) -> Iterator[_Review]:
    queries: set[str] = set()
    traces: set[str] = set()
    passages: dict[tuple[str, int], dict[str, Any]] = {}
    for row in _rows(path, _Review):
        if row.query_id in queries or row.trace_id in traces:
            raise ValueError(f"{path}: duplicate query or trace")
        queries.add(row.query_id)
        traces.add(row.trace_id)
        if bool(row.claims) == bool(row.abstention_reason):
            raise ValueError(f"{path}: expected claims or an abstention")
        if len({claim.sha256 for claim in row.claims}) != len(row.claims):
            raise ValueError(f"{path}: duplicate claim")
        for claim in row.claims:
            for citation in claim.citations:
                key = citation.id, citation.revision
                passage = citation.model_dump(exclude_unset=True)
                if passages.setdefault(key, passage) != passage:
                    raise ValueError(f"{path}: citation text or metadata changed within capture")
        yield row
    if not queries:
        raise ValueError(f"{path}: empty capture")


def prepare(captures: Iterable[Path], *, relevance: bool = False) -> Iterator[dict[str, Any]]:
    cases = {}
    for path in captures:
        for row in _capture(path):
            if not row.claims:
                continue
            items = (
                [row.blind_answer()] if relevance else [c.blind(row.question) for c in row.claims]
            )
            for case in items:
                cases[case["review_id"]] = case
    for key in sorted(cases):
        yield cases[key]


def _votes(items: Iterable[_Verdict | _Relevance]) -> dict[str, str]:
    votes: dict[str, str] = {}
    for item in items:
        if item.review_id in votes:
            raise ValueError(f"duplicate verdict for {item.review_id}")
        votes[item.review_id] = item.verdict
    return votes


def _verdict(votes: dict[str, str], case: dict[str, Any]) -> str:
    key = case["review_id"]
    if key not in votes:
        raise ValueError(f"missing verdict for {key}")
    return votes[key]


def score(
    capture: Path, verdicts: Path, *, relevance: Path | None = None
) -> Iterator[dict[str, Any]]:
    votes = _votes(_rows(verdicts, _Verdict))
    answers = _votes(_rows(relevance, _Relevance)) if relevance is not None else None

    for row in _capture(capture):
        claims = [
            {
                "sha256": claim.sha256,
                "citations": [{"id": c.id, "revision": c.revision} for c in claim.citations],
                "verdict": _verdict(votes, claim.blind(row.question)),
            }
            for claim in row.claims
        ]
        result: dict[str, Any] = {
            "query_id": row.query_id,
            "trace_id": row.trace_id,
            "claims": claims,
        }
        if answers is not None:
            if claims:
                result["answer_relevance"] = _verdict(answers, row.blind_answer())
                result["answer_sha256"] = row.answer_sha256
            else:
                result["answer_relevance"] = "abstained"
        yield result
