"""Check the recorded example on the home page against the filters and verifier it describes."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, literal, select
from sqlalchemy.orm import Session

from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, DocumentElement
from fdre.citations.verifier import AnswerClaim, CitationVerifier
from fdre.retrieval.query import RetrievalCandidate, SearchFilters
from fdre.retrieval.scope import apply_filing_filters

ROOT = Path(__file__).resolve().parents[3]
RECORDED = json.loads((ROOT / "apps/web/app/home-evidence.json").read_text(encoding="utf-8"))[
    "recorded_answer"
]
PASSAGE = f"{RECORDED['quote']} {RECORDED['following_text']}"


@pytest.mark.parametrize(("choice", "found"), [("before", False), ("after", True)])
def test_home_page_dates_match_the_search_filter(choice: str, found: bool) -> None:
    accepted_at = datetime.fromisoformat(RECORDED["filing"]["accepted_at"])
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        document = Document(
            company=Company(ticker="META", cik="0001326801", name="Meta Platforms, Inc."),
            source_type="sec",
            form_type=RECORDED["filing"]["form_type"],
            accession_number=RECORDED["filing"]["accession_number"],
            accepted_at=accepted_at,
            available_at=accepted_at,
        )
        element = DocumentElement(document=document, element_type="text", text=PASSAGE)
        session.add(
            Chunk(document=document, element=element, chunk_text=PASSAGE, chunk_type="text")
        )
        session.flush()

        filters = SearchFilters(as_of=datetime.fromisoformat(RECORDED["as_of"][choice]))
        matches = session.execute(
            apply_filing_filters(select(Chunk, literal(1.0)), filters)
        ).all()

    assert bool(matches) is found


def test_home_page_quote_verifies_against_its_passage() -> None:
    quote = RECORDED["quote"]
    assert RECORDED["quote_amount"] in quote
    verification = CitationVerifier().verify(
        [AnswerClaim(claim_text=quote, citation_chunk_ids=[1], citation_text=quote)],
        [RetrievalCandidate(chunk_id=1, text=PASSAGE, metadata={})],
    )

    assert verification.valid
    assert verification.citations[0].confidence == 1.0
