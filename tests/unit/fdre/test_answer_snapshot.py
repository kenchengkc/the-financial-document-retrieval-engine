from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, DocumentElement, FinancialFact
from fdre.evals.answer_snapshot import write_snapshot
from fdre.evals.datasets import EvalQuestion, EvidenceReference, compute_dataset_sha256
from fdre.evals.evidence import evidence_labels
from fdre.retrieval.query import RetrievalCandidate
from fdre.retrieval.scope import RESEARCH_ARCHIVE_PROFILE

_A = "0000320193-23-000001"
_B = "0000320193-23-000002"
_C = "0000320193-23-000003"
_AVAILABLE = datetime(2023, 12, 31, 19, 0, 0, 123456, tzinfo=timezone(timedelta(hours=-5)))
_CUTOFF = 1_704_067_200_123_456


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    company = Company(ticker="AAPL", cik="0000320193", name="Apple")
    for number, accession in enumerate((_A, _B, _C), 1):
        doc = Document(
            id=number,
            company=company,
            source_type="sec",
            form_type="10-K",
            accession_number=accession,
            available_at=_AVAILABLE,
        )
        element = DocumentElement(document=doc, element_type="text")
        for offset, section in enumerate(("Business", "Other", None)):
            Chunk(
                id=10 * number + offset,
                document=doc,
                element=element,
                chunk_type="text",
                section=section,
                chunk_text="Our   SALES increased. — €",
                metadata_json={"accession_number": accession, "section": section},
            )
    with Session(engine) as session:
        session.add(company)
        session.commit()
        yield session


def test_snapshot_matches_reviewed_evidence_independently_of_retrieved_hits(
    session: Session,
) -> None:
    question = EvalQuestion(
        question_id="q",
        question="Unrelated query text",
        expected_tickers=["OTHER"],
        expected_sections=["Other"],
        relevant_evidence=[
            EvidenceReference.from_quote(accession_number=acc, section="business", quote=quote)
            for acc, quote in [(_A, "sales increased"), (_A, "OUR SALES"), (_B, "our sales")]
        ],
    )
    corpus, queries = StringIO(), StringIO()
    snapshot, evaluation = write_snapshot(
        session, [question], _CUTOFF, corpus=corpus, queries=queries
    )
    assert evaluation == compute_dataset_sha256([question])
    assert snapshot == hashlib.sha256(corpus.getvalue().encode("utf-8")).hexdigest()
    assert [json.loads(row) for row in corpus.getvalue().splitlines()] == [
        {
            "id": str(10 * number + offset),
            "revision": 1,
            "available_at": _CUTOFF,
            "fingerprint": hashlib.sha256(
                f'["{accession}",{section},"Our   SALES increased. — €",'
                '"0000320193","AAPL","10-K","None","None","text"]'.encode()
            ).hexdigest(),
        }
        for number, accession in enumerate((_A, _B, _C), 1)
        for offset, section in enumerate(('"Business"', '"Other"', "null"))
    ]
    assert json.loads(queries.getvalue()) == {
        "query_id": "q",
        "snapshot": snapshot,
        "evaluation": evaluation,
        "cutoff": _CUTOFF,
        "should_abstain": False,
        "relevant": [{"id": str(i), "revision": 1} for i in (10, 12, 20, 22)],
    }
    candidates = [
        RetrievalCandidate(chunk_id=c.id, text=c.chunk_text, metadata=c.metadata_json or {})
        for c in session.scalars(select(Chunk).order_by(Chunk.id))
    ]
    ranked, expected = evidence_labels(question, candidates)
    assert [
        c.chunk_id for c, label in zip(candidates, ranked, strict=True) if label in expected
    ] == [10, 12, 20, 22]


def test_snapshot_changes_when_a_chunk_id_is_reused_for_different_text(session: Session) -> None:
    first = write_snapshot(session, [], _CUTOFF, corpus=StringIO(), queries=StringIO())
    chunk = session.get(Chunk, 32)
    assert chunk is not None
    chunk.chunk_text = "Amended disclosure."
    session.flush()
    second = write_snapshot(session, [], _CUTOFF, corpus=StringIO(), queries=StringIO())
    assert first != second


def test_archive_and_unavailable_evidence_cannot_supply_labels(session: Session) -> None:
    archive = session.get(Document, 1)
    assert archive is not None
    archive.metadata_json = {"research_archive": {"profile": RESEARCH_ARCHIVE_PROFILE}}
    archive.available_at = None
    session.flush()
    questions = [
        EvalQuestion(
            question_id="missing",
            question="Missing",
            relevant_evidence=[EvidenceReference.from_quote(accession_number=_A, quote="sales")],
        ),
        EvalQuestion(question_id="empty", question="No references", relevant_chunk_ids=[20]),
        EvalQuestion(
            question_id="abstain",
            question="Abstain",
            should_abstain=True,
            relevant_evidence=[EvidenceReference.from_quote(accession_number=_B, quote="sales")],
        ),
    ]
    session.add(Document())  # A read-only export must never flush pending writes.
    corpus, queries = StringIO(), StringIO()
    snapshot, evaluation = write_snapshot(
        session, questions, _CUTOFF, corpus=corpus, queries=queries
    )
    assert len(corpus.getvalue().splitlines()) == 6
    assert [json.loads(row) for row in queries.getvalue().splitlines()] == [
        {
            "query_id": q.question_id,
            "snapshot": snapshot,
            "evaluation": evaluation,
            "cutoff": _CUTOFF,
            "should_abstain": q.should_abstain,
            "relevant": [],
            **({"missing_reason": "missing_filing"} if q.question_id == "missing" else {}),
        }
        for q in questions
    ]


def test_changed_sections_are_diagnosed_without_relaxing_labels(session: Session) -> None:
    unknown = session.get(Chunk, 12)
    assert unknown is not None
    unknown.section = "Other"
    session.flush()
    questions = [
        EvalQuestion(
            question=quote,
            relevant_evidence=[
                EvidenceReference.from_quote(
                    accession_number=_A, section="Business risks", quote=quote
                )
            ],
        )
        for quote in ("our sales", "different quote")
    ]
    queries = StringIO()
    write_snapshot(session, questions, _CUTOFF, corpus=StringIO(), queries=queries)
    rows = [json.loads(row) for row in queries.getvalue().splitlines()]
    assert [row["missing_reason"] for row in rows] == ["section_mismatch", "missing_quote"]
    assert not any(row["relevant"] for row in rows)


@pytest.mark.parametrize(
    "invalid",
    [
        EvalQuestion(question="q", split="holdout"),
        EvalQuestion(question="q", as_of="2024-01-01"),
        EvalQuestion(question="q", question_id=" "),
        EvalQuestion(question="q", question_id="duplicate"),
        EvalQuestion(
            question="q",
            relevant_evidence=[
                EvidenceReference.from_quote(accession_number=_A, quote="sales").model_copy(
                    update={"accession_number": None}
                )
            ],
        ),
    ],
)
def test_invalid_roster_rejected_before_export(session: Session, invalid: EvalQuestion) -> None:
    corpus, queries = StringIO(), StringIO()
    with pytest.raises(ValueError):
        write_snapshot(
            session,
            [EvalQuestion(question="other", question_id="duplicate"), invalid],
            _CUTOFF,
            corpus=corpus,
            queries=queries,
        )
    assert corpus.getvalue() == queries.getvalue() == ""


@pytest.mark.parametrize("cutoff", [True, 2**63, -(2**63) - 1])
def test_invalid_cutoff(session: Session, cutoff: int) -> None:
    with pytest.raises(ValueError, match="cutoff"):
        write_snapshot(session, [], cutoff, corpus=StringIO(), queries=StringIO())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("available_at", None),
        ("available_at", _AVAILABLE + timedelta(microseconds=1)),
        ("source_type", "other"),
        ("accession_number", ""),
        ("accession_number", _A),
    ],
)
def test_invalid_sources_fail_even_outside_reviewed_filings(
    session: Session, field: str, value: object
) -> None:
    document = session.get(Document, 3)
    assert document is not None
    setattr(document, field, value)
    session.flush()
    with pytest.raises(ValueError):
        write_snapshot(
            session, [EvalQuestion(question="q")], _CUTOFF, corpus=StringIO(), queries=StringIO()
        )


def test_financial_gate_inputs_are_part_of_the_snapshot(session: Session) -> None:
    before = write_snapshot(session, [], _CUTOFF, corpus=StringIO(), queries=StringIO())
    fact = FinancialFact(
        ticker="AAPL",
        company_id=1,
        document_id=1,
        concept="Revenues",
        canonical_metric="revenue",
        value=10,
        accession_number=_A,
        available_at=_AVAILABLE + timedelta(microseconds=1),
    )
    session.add(fact)
    session.flush()
    with pytest.raises(ValueError, match="cutoff"):
        write_snapshot(session, [], _CUTOFF, corpus=StringIO(), queries=StringIO())
    fact.available_at = _AVAILABLE
    session.flush()
    exported = StringIO()
    after = write_snapshot(session, [], _CUTOFF, corpus=exported, queries=StringIO())
    assert before != after
    assert json.loads(exported.getvalue().splitlines()[-1])["id"] == f"fact:{fact.id}"


def test_edit_to_a_reference_in_the_same_chunk_changes_evaluation(session: Session) -> None:
    def digests(quote: str) -> tuple[str, str]:
        question = EvalQuestion(
            question="Sales?",
            relevant_evidence=[EvidenceReference.from_quote(accession_number=_A, quote=quote)],
        )
        return write_snapshot(session, [question], _CUTOFF, corpus=StringIO(), queries=StringIO())

    first, second = digests("sales"), digests("sales increased")
    assert first[0] == second[0]
    assert first[1] != second[1]


def test_export_reads_complete_text_free_traces_from_mlflow(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_ENABLE_TELEMETRY", "false")
    mlflow = pytest.importorskip("mlflow")
    from scripts.benchmarks.answer_traces import export

    from apps.api.app.config import Settings
    from fdre.answering.nodes import ExtractiveAnswerGenerator, WorkflowContext
    from fdre.citations.verifier import CitationVerifier
    from fdre.indexing.embeddings import LocalHashEmbeddingProvider, rebuild_embeddings

    context = WorkflowContext(
        session,
        Settings(EMBEDDING_PROVIDER="local_hash", RERANKER_PROVIDER="none", MIN_RETRIEVAL_SCORE=0),
        ExtractiveAnswerGenerator(),
        CitationVerifier(),
    )
    questions = [
        EvalQuestion(
            question="Did our sales change?",
            relevant_evidence=[
                EvidenceReference.from_quote(accession_number=a, quote="Our sales increased")
                for a in (_A, _B, _C)
            ],
        ),
        EvalQuestion(question="Should I buy AAPL?", should_abstain=True),
    ]
    destination = tmp_path / "export"
    with pytest.raises(ValueError, match="no indexed embeddings"):
        export(context, questions, _CUTOFF, destination)
    assert not destination.exists()
    rebuild_embeddings(session, LocalHashEmbeddingProvider())
    export(context, questions, _CUTOFF, destination)
    with pytest.raises(FileExistsError):
        export(context, questions, _CUTOFF, destination)

    raw = (destination / "traces.jsonl").read_text()
    assert "Our   SALES" not in raw and "mlflow.user" not in raw and str(tmp_path) not in raw
    assert all(q.question not in raw for q in questions)
    traces = [mlflow.entities.Trace.from_json(line) for line in raw.splitlines()]
    assert len(traces) == 2
    claims = [json.loads(row) for row in (destination / "claims.jsonl").read_text().splitlines()]
    assert [c["claim_contains_reference"] for c in claims] == [True, False]
    for trace, claim, question in zip(traces, claims, questions, strict=True):
        assert trace.info.trace_id == claim["trace_id"]
        spans = {span.name: span for span in trace.data.spans}
        assert spans.keys() == {"answer", "retrieve", "search"}
        assert spans["search"].parent_id == spans["retrieve"].span_id
        assert spans["retrieve"].parent_id == spans["answer"].span_id
        for span in spans.values():
            assert span.inputs["evaluation"] == compute_dataset_sha256(questions)
            assert span.inputs["query_id"] == question.question_id
            assert span.inputs["cutoff"] == _CUTOFF
        result = spans["answer"].outputs
        assert result["gate_passed"] is not question.should_abstain
        assert result["abstained"] is question.should_abstain
        assert bool(result["context"]) is not question.should_abstain
        assert bool(result["citations"]) is not question.should_abstain


@pytest.mark.parametrize("field", ["ticker", "cik", "source_url", "accession_number"])
def test_inconsistent_citation_is_not_admitted_to_a_report(session: Session, field: str) -> None:
    from fdre.evals.answer_trace import claim_contains_reference

    with pytest.raises(ValueError, match=field):
        claim_contains_reference(
            session,
            EvalQuestion(question="Sales?"),
            {
                "answer": {"answer_text": "Sales", "claims": [{"claim_text": "Sales"}]},
                "citations": [
                    {"chunk_id": 10, "metadata": {field: "another filing"}, "claim_text": "Sales"}
                ],
            },
        )


def test_frozen_replay_inputs_identify_their_filings_and_questions() -> None:
    import csv

    from fdre.evals.datasets import load_jsonl_dataset

    data = Path(__file__).resolve().parents[3] / "data/evals"
    replay = data / "answer_replay"
    with (replay / "filings.csv").open(encoding="utf-8") as stream:
        filings = list(csv.DictReader(stream))
    by_accession = {row["accession_number"]: row for row in filings}
    assert len(by_accession) == len(filings) == 724
    assert [row["cohort"] for row in filings] == ["base"] * 289 + ["additional"] * 435
    with (replay / "sources.csv").open(encoding="utf-8") as stream:
        sources = list(csv.DictReader(stream))
    probes = [
        q
        for name in ("filing_facts", "share_counts", "annual_amounts")
        for q in load_jsonl_dataset(replay / f"{name}.jsonl")
    ]
    for probe, source in zip(probes, sources, strict=True):
        assert probe.split == "development" and source["question_id"] == probe.question_id
        (reference,) = probe.relevant_evidence
        assert reference.accession_number == source["accession_number"]
        filing = by_accession[reference.accession_number]
        assert filing["ticker"] == reference.ticker
        assert filing["cohort"] == "base"
    original = load_jsonl_dataset(data / "retrieval_benchmark.jsonl")
    development = [q for q in original if q.split == "development"]
    assert compute_dataset_sha256(development + probes) == (
        "26780e5263022f5ef1fbaee57f0c978ee467ef8cacd09dc2ab756e9b09cab0df"
    )
