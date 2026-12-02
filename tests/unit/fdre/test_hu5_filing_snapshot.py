from datetime import UTC, datetime

from fdre.research.hu5_filing_snapshot import load_hu5_filing_snapshot, load_hu5_risk_changes


def test_snapshot_includes_original_prior_filings_and_acceptance_times() -> None:
    filings = load_hu5_filing_snapshot()
    by_accession = {filing.accession_number: filing for filing in filings}
    assert len(by_accession) == len(filings) == 5701
    assert len({filing.cik for filing in filings}) == 250
    # EDGAR lists this American Express filing at noon Eastern, before the market closed.
    filing = by_accession["0000004962-26-000322"]
    assert filing.cik == "0000004962"
    assert filing.available_at == filing.accepted_at == datetime(2026, 7, 24, 16, 0, 43, tzinfo=UTC)


def test_packaged_risk_counts_reference_original_filings_and_priors() -> None:
    filings = {filing.document_id: filing for filing in load_hu5_filing_snapshot()}
    changes = load_hu5_risk_changes()
    assert len(changes) == 4689
    source_ids = set(changes)
    for current_id, (prior_id, _) in changes.items():
        current, prior = filings[current_id], filings[prior_id]
        assert current.cik == prior.cik
        assert prior.available_at <= current.available_at
        source_ids.add(prior_id)
    assert len(source_ids) == 5096
