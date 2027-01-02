from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from scripts.benchmarks.claim_review import main


def _write(path: Path, *rows: dict[str, Any]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def _run(output: Path, command: str, *inputs: Path | str) -> list[dict[str, Any]]:
    main([command, *map(str, inputs), "--output", str(output)])
    assert output.stat().st_mode & 0o777 == 0o600
    return [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]


def _capture() -> dict[str, Any]:
    from fdre.evals.answer_trace import review_row

    return review_row(
        "private-q",
        "tr-private",
        {
            "user_query": "What were sales?",
            "abstention_reason": None,
            "answer": {
                "answer_text": "€32 million. Sales fell.",
                "claims": [
                    {"claim_text": "€32 million.", "citation_chunk_ids": [91, 3]},
                    {"claim_text": "Sales fell.", "citation_chunk_ids": [3]},
                ],
            },
            "evidence": [
                {
                    "chunk_id": key,
                    "text": text,
                    "metadata": {"ticker": "ABC", "section": "Results"},
                }
                for key, text in [(3, "Sales fell to €32 million."), (91, "Revenue €32 million.")]
            ],
        },
    )


_ABSTAIN = {
    "query_id": "q2",
    "trace_id": "t2",
    "question": "Should I buy shares?",
    "claims": [],
    "abstention_reason": "Cannot give advice.",
}


def test_blind_then_restore_claims_with_abstention_and_other_arm(tmp_path: Path) -> None:
    row = _capture()
    other = _capture()
    other["trace_id"] = "other-arm"
    other["claims"][0]["citations"].reverse()
    first = _write(tmp_path / "first", row, _ABSTAIN)
    second = _write(tmp_path / "second", other)
    deck = _run(tmp_path / "deck", "prepare", first, second)
    assert _run(tmp_path / "reversed", "prepare", second, first) == deck
    assert len(deck) == 3
    assert [case["review_id"] for case in deck] == sorted(case["review_id"] for case in deck)
    decisions = []
    for case in deck:
        assert set(case) == {"question", "text", "citations", "review_id"}
        assert case["question"] == "What were sales?"
        assert "private" not in json.dumps(case)
        ids = [c["id"] for c in case["citations"]]
        verdict = {"91,3": "supported", "3,91": "unclear", "3": "unsupported"}[",".join(ids)]
        decisions.append({"review_id": case["review_id"], "verdict": verdict})
    labels = _write(tmp_path / "labels", *reversed(decisions))
    scored, declined = _run(tmp_path / "support", "score", first, labels)
    assert declined == {"query_id": "q2", "trace_id": "t2", "claims": []}
    assert scored == {
        "query_id": "private-q",
        "trace_id": "tr-private",
        "claims": [
            {
                "sha256": hashlib.sha256("€32 million.".encode()).hexdigest(),
                "citations": [{"id": "91", "revision": 1}, {"id": "3", "revision": 1}],
                "verdict": "supported",
            },
            {
                "sha256": hashlib.sha256(b"Sales fell.").hexdigest(),
                "citations": [{"id": "3", "revision": 1}],
                "verdict": "unsupported",
            },
        ],
    }


def test_no_verdict_needed_for_all_abstentions_and_output_is_exclusive(tmp_path: Path) -> None:
    capture = _write(tmp_path / "capture", _ABSTAIN)
    deck = tmp_path / "deck"
    assert _run(deck, "prepare", capture) == []
    assert _run(tmp_path / "support", "score", capture, deck) == [
        {"query_id": "q2", "trace_id": "t2", "claims": []}
    ]
    with pytest.raises(SystemExit):
        _run(deck, "prepare", _write(tmp_path / "other", _capture()))
    assert deck.read_bytes() == b""


@pytest.mark.parametrize("verdict", ["responsive", "nonresponsive", "unclear"])
def test_blind_whole_answers_separately_from_citations(tmp_path: Path, verdict: str) -> None:
    first = _write(tmp_path / "first", _capture(), _ABSTAIN)
    other = _capture()
    other["trace_id"] = "other-arm"
    other["claims"][0]["citations"].reverse()
    second = _write(tmp_path / "second", other)
    deck = _run(tmp_path / "answers", "prepare", "--relevance", first, second)
    expected = '{"answer":"€32 million. Sales fell.","question":"What were sales?"}'
    key = hashlib.sha256(expected.encode()).hexdigest()
    assert deck == [{"review_id": key, **json.loads(expected)}]

    support = _run(tmp_path / "claims", "prepare", first, second)
    votes = _write(
        tmp_path / "votes",
        *({"review_id": c["review_id"], "verdict": "supported"} for c in support),
    )
    relevance = _write(tmp_path / "relevance", {"review_id": key, "verdict": verdict})
    legacy = _run(tmp_path / "legacy", "score", first, votes)
    scored = _run(tmp_path / "scored", "score", first, votes, "--relevance", relevance)
    digest = hashlib.sha256("€32 million. Sales fell.".encode()).hexdigest()
    assert scored == [
        legacy[0] | {"answer_relevance": verdict, "answer_sha256": digest},
        legacy[1] | {"answer_relevance": "abstained"},
    ]
    (rescored,) = _run(tmp_path / "other", "score", second, votes, "--relevance", relevance)
    assert rescored["trace_id"] == "other-arm" and rescored["answer_relevance"] == verdict
    assert rescored["claims"] != scored[0]["claims"]


def test_repeated_claims_preserve_the_emitted_answer(tmp_path: Path) -> None:
    from fdre.evals.answer_trace import review_row

    answer = "Sales fell. Sales fell."
    row = review_row(
        "q",
        "t",
        {
            "user_query": "What happened?",
            "answer": {
                "answer_text": answer,
                "claims": [
                    {"claim_text": "Sales fell.", "citation_chunk_ids": [i]} for i in (1, 2)
                ],
            },
            "evidence": [{"chunk_id": i, "text": "Sales fell.", "metadata": {}} for i in (1, 2)],
        },
    )
    assert len(row["claims"]) == 1
    assert row["answer_text"] == answer
    assert row["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest()
    path = _write(tmp_path / "capture", row)
    (case,) = _run(tmp_path / "answers", "prepare", "--relevance", path)
    assert case["answer"] == answer


@pytest.mark.parametrize("failure", ["legacy", "tampered", "absent_text", "absent_digest"])
def test_answer_checks_require_the_exact_emitted_text_and_digest(
    tmp_path: Path, failure: str
) -> None:
    row = _capture()
    path = _write(tmp_path / "capture", row)
    (case,) = _run(tmp_path / "answers", "prepare", "--relevance", path)
    relevance = _write(
        tmp_path / "relevance", {"review_id": case["review_id"], "verdict": "responsive"}
    )
    cases = _run(tmp_path / "claims", "prepare", path)
    votes = _write(
        tmp_path / "votes",
        *({"review_id": c["review_id"], "verdict": "supported"} for c in cases),
    )
    if failure in ("legacy", "absent_text"):
        del row["answer_text"]
    if failure in ("legacy", "absent_digest"):
        del row["answer_sha256"]
    if failure == "tampered":
        row["answer_text"] += " "
    _write(path, row)
    if failure == "legacy":
        assert _run(tmp_path / "legacy", "prepare", path) == cases
        assert _run(tmp_path / "legacy-score", "score", path, votes)[0]["claims"]
    with pytest.raises(SystemExit):
        _run(tmp_path / "invalid", "prepare", "--relevance", path)
    with pytest.raises(SystemExit):
        _run(tmp_path / "score", "score", path, votes, "--relevance", relevance)
    assert not (tmp_path / "invalid").exists()
    assert not (tmp_path / "score").exists()


@pytest.mark.parametrize("failure", ["missing", "duplicate", "wrong_task", "reordered"])
def test_invalid_answer_review_cannot_publish_partial_scores(tmp_path: Path, failure: str) -> None:
    row = _capture()
    capture = _write(tmp_path / "capture", _ABSTAIN, row)
    (case,) = _run(tmp_path / "answers", "prepare", "--relevance", capture)
    labels = [{"review_id": case["review_id"], "verdict": "responsive"}]
    if failure == "missing":
        labels.clear()
    elif failure == "duplicate":
        labels.append(labels[0])
    elif failure == "wrong_task":
        labels[0]["verdict"] = "supported"
    else:
        row["claims"].reverse()
        row["answer_text"] = "Sales fell. €32 million."
        row["answer_sha256"] = hashlib.sha256(row["answer_text"].encode()).hexdigest()
        _write(capture, _ABSTAIN, row)
    cases = _run(tmp_path / "claims", "prepare", capture)
    votes = _write(
        tmp_path / "votes",
        *({"review_id": c["review_id"], "verdict": "supported"} for c in cases),
    )
    relevance = _write(tmp_path / "relevance", *labels)
    with pytest.raises(SystemExit) as error:
        _run(tmp_path / "score", "score", capture, votes, "--relevance", relevance)
    assert error.value.code == 2 and not (tmp_path / "score").exists()


@pytest.mark.parametrize("failure", ["duplicate", "missing", "unknown", "source", "question"])
def test_score_rejects_invalid_or_stale_assessment_without_partial_output(
    tmp_path: Path, failure: str
) -> None:
    row = _capture()
    capture = _write(tmp_path / "capture", _ABSTAIN, row)
    cases = _run(tmp_path / "deck", "prepare", capture)
    votes = [{"review_id": case["review_id"], "verdict": "supported"} for case in cases]
    if failure == "duplicate":
        votes.append(votes[0])
    elif failure == "missing":
        votes.pop()
    elif failure == "unknown":
        votes[0]["verdict"] = "maybe"
    elif failure == "source":
        row["claims"][0]["citations"][0]["text"] = "Revenue was €3 million."
    else:
        row["question"] = "New question?"
    _write(capture, _ABSTAIN, row)
    with pytest.raises(SystemExit) as error:
        _run(tmp_path / "support", "score", capture, _write(tmp_path / "votes", *votes))
    assert error.value.code == 2
    assert not (tmp_path / "support").exists()


@pytest.mark.parametrize(
    "failure", ["id", "query", "claim", "citation", "hash", "empty", "type", "key", "leak"]
)
@pytest.mark.parametrize("flags", [(), ("--relevance",)])
def test_malformed_capture_never_publishes_a_deck(
    tmp_path: Path, failure: str, flags: tuple[str, ...]
) -> None:
    row = _capture()
    claims = row["claims"]
    citations = claims[0]["citations"]
    if failure == "id":
        row["trace_id"] = "t2"
    elif failure == "query":
        row["query_id"] = "q2"
    elif failure == "claim":
        claims.append(claims[0])
    elif failure == "citation":
        citations.append(citations[0])
    elif failure == "hash":
        claims[0]["text"] = "€32 billion."
    elif failure == "empty":
        claims.clear()
    elif failure == "type":
        citations[0]["revision"] = True
    elif failure == "leak":
        citations[0]["reader"] = "checked"
    path = _write(tmp_path / "input", _ABSTAIN, row)
    if failure == "key":
        data = path.read_text().replace('"revision": 1', '"revision": 2, "revision": 1')
        path.write_text(data)
    with pytest.raises(SystemExit) as error:
        _run(tmp_path / "deck", "prepare", *flags, path)
    assert error.value.code == 2
    assert not (tmp_path / "deck").exists()


@pytest.mark.parametrize("field", ["text", "ticker"])
@pytest.mark.parametrize("same_query", [True, False])
def test_reused_passage_must_be_consistent_within_capture(
    tmp_path: Path, field: str, same_query: bool
) -> None:
    first, second = _capture(), _capture()
    second.update(query_id="another", trace_id="another-trace")
    second["claims"] = second["claims"][1:]
    second["claims"][0]["citations"][0][field] = "Different"
    assert (
        len(
            _run(
                tmp_path / "independent",
                "prepare",
                _write(tmp_path / "first", first),
                _write(tmp_path / "second", second),
            )
        )
        == 3
    )
    if same_query:
        first["claims"][1] = second["claims"][0]
    rows = [first] if same_query else [first, second]
    with pytest.raises(SystemExit) as error:
        _run(tmp_path / "deck", "prepare", _write(tmp_path / "combined", *rows))
    assert error.value.code == 2
    assert not (tmp_path / "deck").exists()
