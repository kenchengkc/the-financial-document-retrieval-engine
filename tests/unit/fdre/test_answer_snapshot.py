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


def test_scope_separates_filter_exclusions_from_eligible_search_misses(session: Session) -> None:
    from fdre.answering.state import AnswerWorkflowState
    from fdre.evals.answer_trace import reference_scope

    filters = {"accession_numbers": [_B], "sections": ["Business"]}
    state: AnswerWorkflowState = {"filters": filters, "retrieved_candidates": []}
    assert reference_scope(session, [10, 11], state) == {
        "status": "filtered",
        "excluded_by": {"10": ["accession_numbers"], "11": ["accession_numbers", "sections"]},
    }
    assert reference_scope(session, [10, 20], state) == {
        "status": "eligible_miss",
        "excluded_by": {"10": ["accession_numbers"], "20": []},
    }
    assert reference_scope(session, [], state) == {"status": "no_reference", "excluded_by": {}}
    state["retrieved_candidates"] = [{"chunk_id": 20}]
    assert reference_scope(session, [10, 20], state)["status"] == "hit"


def test_scope_accounts_for_the_dedicated_table_route(session: Session) -> None:
    from fdre.answering.state import AnswerWorkflowState
    from fdre.evals.answer_trace import reference_scope

    chunk = session.get(Chunk, 10)
    assert chunk and chunk.element
    chunk.element.element_type = "table"
    session.flush()
    state: AnswerWorkflowState = {
        "filters": {"element_types": ["figure"]},
        "retrieved_candidates": [],
    }
    assert reference_scope(session, [10], state)["status"] == "filtered"
    state["route"] = ["text", "tables"]
    assert reference_scope(session, [10], state)["status"] == "eligible_miss"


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
    scope = [json.loads(row) for row in (destination / "scope.jsonl").read_text().splitlines()]
    assert [s["status"] for s in scope] == ["hit", "no_reference"]
    assert [s["trace_id"] for s in scope] == [c["trace_id"] for c in claims]
    assert [s["query_id"] for s in scope] == [q.question_id for q in questions]
    assert "Our   SALES" not in json.dumps(scope)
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


def test_holdout_capture_requires_exact_frozen_roster(session: Session) -> None:
    questions = [EvalQuestion(question="What changed?", split="holdout", should_abstain=True)]
    fingerprint = compute_dataset_sha256(questions)
    for changed in (
        [EvalQuestion(question="Other?", split="holdout", should_abstain=True)],
        [*questions, EvalQuestion(question="Dev?")],
    ):
        out = StringIO()
        with pytest.raises(ValueError, match="holdout"):
            write_snapshot(
                session,
                changed,
                _CUTOFF,
                corpus=out,
                queries=StringIO(),
                holdout_sha256=fingerprint,
            )
        assert not out.getvalue()
    roster = StringIO()
    _, digest = write_snapshot(
        session, questions, _CUTOFF, corpus=StringIO(), queries=roster, holdout_sha256=fingerprint
    )
    assert digest == fingerprint
    assert json.loads(roster.getvalue())["query_id"] == questions[0].question_id


def test_export_reads_complete_review_bound_to_claim_and_cited_passage(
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
    rebuild_embeddings(session, LocalHashEmbeddingProvider())
    questions = [
        EvalQuestion(question="Did our sales change?"),
        EvalQuestion(question="Should we short AAPL?", should_abstain=True),
    ]
    dest = tmp_path / "review-run"
    export(context, questions, _CUTOFF, dest, review=True)
    assert dest.stat().st_mode & 0o077 == 0
    assert (dest / "review.jsonl").stat().st_mode & 0o077 == 0
    raw = (dest / "traces.jsonl").read_text()
    reviews = [json.loads(line) for line in (dest / "review.jsonl").read_text().splitlines()]
    assert len(reviews) == 2
    for line, row, query in zip(raw.splitlines(), reviews, questions, strict=True):
        trace = mlflow.entities.Trace.from_json(line)
        root = next(span for span in trace.data.spans if span.name == "answer")
        assert row["trace_id"] == trace.info.trace_id
        assert row["query_id"] == query.question_id
        assert row["question"] == query.question
        assert query.question not in raw
        if query.should_abstain:
            assert root.outputs["claims"] == row["claims"] == []
            assert "answer_sha256" not in root.outputs and "answer_text" not in row
            continue
        digest = hashlib.sha256(row["answer_text"].encode()).hexdigest()
        assert root.outputs["answer_sha256"] == row["answer_sha256"] == digest
        (claim,) = row["claims"]
        (passage,) = claim["citations"]
        assert passage["text"] == "Our   SALES increased. — €"
        assert claim["text"] == "Our SALES increased."
        assert claim["text"] not in raw and passage["text"] not in raw
        assert root.outputs["claims"] == [
            {
                "sha256": hashlib.sha256(claim["text"].encode()).hexdigest(),
                "citations": [{"id": passage["id"], "revision": 1}],
            }
        ]


def test_generated_reference_quote_does_not_rescue_a_wrong_citation(session: Session) -> None:
    from fdre.evals.answer_trace import claim_contains_reference

    # The model reproduced a cover count but pointed to the IPO in the same filing.
    cover, ipo = session.get(Chunk, 10), session.get(Chunk, 11)
    assert cover and ipo
    cover.chunk_text = "There were 2,409,898,936 shares of common stock outstanding."
    ipo.chunk_text = "The IPO resulted in the issuance of 198,734,444 shares."
    question = EvalQuestion(
        question="What was the outstanding share count?",
        relevant_evidence=[
            EvidenceReference.from_quote(accession_number=_A, quote=cover.chunk_text)
        ],
    )
    for cited, matched in [(ipo, False), (cover, True)]:
        claim = {"claim_text": cover.chunk_text}
        assert (
            claim_contains_reference(
                session,
                question,
                {
                    "answer": {"answer_text": cover.chunk_text, "claims": [claim]},
                    "citations": [{**claim, "chunk_id": cited.id, "metadata": {}}],
                },
            )
            is matched
        )


def test_review_merges_identical_assertions_and_keeps_both_sources() -> None:
    from fdre.evals.answer_trace import review_row

    text = "ABC had sales of $2 million in 2024."
    result = review_row(
        "q",
        "tr",
        {
            "user_query": "Sales?",
            "evidence": [{"chunk_id": i, "metadata": {}, "text": text} for i in [8, 12]],
            "answer": {
                "answer_text": f"{text} {text}",
                "claims": [{"claim_text": text, "citation_chunk_ids": [i]} for i in [8, 12]],
            },
        },
    )
    (claim,) = result["claims"]
    assert result["answer_text"] == f"{text} {text}"
    assert claim["text"] == text
    assert [s["id"] for s in claim["citations"]] == ["8", "12"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("accession_number", _B),
        ("company_name", "Another issuer"),
        ("ticker", "OTHER"),
        ("filing_date", "2024-03-01"),
    ],
)
def test_stale_context_cannot_be_used_for_citation_repair(
    session: Session, field: str, value: str
) -> None:
    chunk = session.get(Chunk, 10)
    assert chunk is not None
    chunk.metadata_json = {**(chunk.metadata_json or {}), field: value}
    session.flush()
    with pytest.raises(ValueError, match=field):
        write_snapshot(session, [], _CUTOFF, corpus=StringIO(), queries=StringIO())


def test_frozen_claim_study_uses_new_issuers_and_source_derived_targets() -> None:
    from fdre.evals.datasets import load_jsonl_dataset, normalize_evidence_text

    data = Path(__file__).resolve().parents[3] / "data/evals"
    held = load_jsonl_dataset(data / "claim_support/holdout.jsonl")
    assert compute_dataset_sha256(held) == (
        "4a3f5145d5f2632fed93a9d3615542d1aafab6be9b63ea6ea5992300dbafd610"
    )
    prior = [
        q
        for path in [
            data / "retrieval_benchmark.jsonl",
            *sorted((data / "answer_replay").glob("*.jsonl")),
            data / "claim_support/development.jsonl",
        ]
        for q in load_jsonl_dataset(path)
        if q.split == "development"
    ]
    used = {ticker for q in prior for ticker in q.expected_tickers}
    used.update(ref.ticker for q in prior for ref in q.relevant_evidence if ref.ticker)
    for q in held:
        assert q.split == "holdout" and q.question not in {dev.question for dev in prior}
        (ticker,) = q.expected_tickers
        assert ticker not in used
        if q.should_abstain:
            assert q.metadata["reason"] and not q.relevant_evidence
        else:
            (source,) = q.relevant_evidence
            assert source.ticker == ticker
            assert normalize_evidence_text(q.metadata["expected_answer"]) in source.normalized_quote
