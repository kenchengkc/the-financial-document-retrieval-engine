from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from fdre.research import hu5_multiclass as multiclass
from fdre.research.experiments.event_study import (
    EventStudyConfig,
    EventWindow,
    FilingEvent,
    MarketBar,
)
from fdre.research.experiments.walk_forward import WalkForwardConfig
from fdre.research.historical_universe import (
    SecurityIdentityRecord,
    UniverseMembershipRecord,
)
from fdre.research.hu5_universe import HU5UniverseRecords, build_hu5_universe_gate


def _membership(security_id: int) -> UniverseMembershipRecord:
    return UniverseMembershipRecord(
        universe_code="sp500",
        security_id=security_id,
        effective_from=date(2020, 1, 1),
        effective_to=None,
        source_hash=f"membership-{security_id}",
        verification_status="verified",
    )


def _identity(security_id: int, cik: str, symbol: str) -> SecurityIdentityRecord:
    return SecurityIdentityRecord(
        security_id=security_id,
        cik=cik,
        symbol=symbol,
        effective_from=date(2020, 1, 1),
        effective_to=None,
        source_hash=f"identity-{security_id}",
        verification_status="verified",
    )


def _event() -> FilingEvent:
    return FilingEvent(
        ticker="CURRENT",
        accession_number="0001-20-000001",
        available_at=datetime(2020, 6, 1, 12, tzinfo=UTC),
        max_source_available_at=datetime(2020, 6, 1, 12, tzinfo=UTC),
        feature_value=1.0,
    )


def test_multiclass_resolver_keeps_one_issuer_observation_and_all_lineage() -> None:
    records = HU5UniverseRecords(
        memberships=(_membership(1), _membership(2)),
        identities=(
            _identity(1, "0000000001", "AAA"),
            _identity(2, "0000000001", "AAB"),
        ),
    )
    gate = build_hu5_universe_gate(
        records,
        universe_code="sp500",
        window_start=date(2020, 6, 1),
        window_end=date(2020, 6, 1),
    )
    event = _event()

    resolved = multiclass.resolve_hu5_events_multiclass(
        [event],
        cik_by_accession={event.accession_number: "0000000001"},
        records=records,
        gate=gate,
    )

    assert len(resolved.events) == 1
    assert resolved.events[0].ticker == "CIK-0000000001"
    assert len(resolved.lineage) == 2
    assert resolved.multiclass_event_count == 1
    assert not resolved.unresolved_accessions
    mapping = resolved.outcome_mappings[0]
    assert mapping.symbols == ("AAA", "AAB")
    assert mapping.observation_ticker == "CIK-0000000001"
    assert mapping.is_multiclass is True
    assert resolved.outcome_mapping_id
    assert resolved.universe_lineage_id


def test_single_class_resolver_preserves_existing_historical_symbol() -> None:
    records = HU5UniverseRecords(
        memberships=(_membership(1),),
        identities=(_identity(1, "0000000001", "OLD"),),
    )
    gate = build_hu5_universe_gate(
        records,
        universe_code="sp500",
        window_start=date(2020, 6, 1),
        window_end=date(2020, 6, 1),
    )
    event = _event()

    resolved = multiclass.resolve_hu5_events_multiclass(
        [event],
        cik_by_accession={event.accession_number: "0000000001"},
        records=records,
        gate=gate,
    )

    assert resolved.events[0].ticker == "OLD"
    assert resolved.outcome_mappings[0].symbols == ("OLD",)
    assert resolved.outcome_mappings[0].is_multiclass is False


def test_multiclass_outcome_is_equal_weight_mean_then_benchmark_adjusted() -> None:
    event = _event().model_copy(update={"ticker": "CIK-0000000001"})
    mapping = multiclass.HU5EventOutcomeMapping(
        accession_number=event.accession_number,
        as_of="2020-06-01",
        snapshot_id="snapshot",
        cik="0000000001",
        observation_ticker=event.ticker,
        components=(
            multiclass.HU5OutcomeComponent(1, "AAA", "m1", "i1"),
            multiclass.HU5OutcomeComponent(2, "AAB", "m2", "i2"),
        ),
    )
    config = EventStudyConfig(
        benchmark_ticker="SPY",
        windows=[EventWindow(start=1, end=2)],
        bootstrap_iterations=100,
    )
    bars = [
        MarketBar(ticker="SPY", date=date(2020, 6, 1), adjusted_close=100),
        MarketBar(ticker="SPY", date=date(2020, 6, 2), adjusted_close=100),
        MarketBar(ticker="SPY", date=date(2020, 6, 3), adjusted_close=110),
        MarketBar(ticker="AAA", date=date(2020, 6, 2), adjusted_close=100),
        MarketBar(ticker="AAA", date=date(2020, 6, 3), adjusted_close=120),
        MarketBar(ticker="AAB", date=date(2020, 6, 2), adjusted_close=200),
        MarketBar(ticker="AAB", date=date(2020, 6, 3), adjusted_close=220),
    ]

    (endpoints,) = multiclass.resolve_hu5_multiclass_endpoints(
        [event], bars, config, {event.accession_number: mapping}
    )
    assert endpoints.event_session == date(2020, 6, 1)
    assert endpoints.benchmark == (bars[1], bars[2])
    assert endpoints.components == ((bars[3], bars[4]), (bars[5], bars[6]))

    outcomes = multiclass._multi_class_event_returns(
        [event],
        bars,
        config,
        {event.accession_number: mapping},
    )

    assert len(outcomes) == 1
    assert outcomes[0].asset_return == pytest.approx(0.15)
    assert outcomes[0].benchmark_return == pytest.approx(0.10)
    assert outcomes[0].abnormal_return == pytest.approx(0.05)
    assert outcomes[0].ticker == "CIK-0000000001"


@pytest.mark.parametrize(
    ("missing_ticker", "expected_reason", "expected_missing"),
    [
        ("SPY", "benchmark_window_unavailable", ()),
        ("AAB", "component_endpoint_unavailable", ("AAB",)),
    ],
)
def test_missing_endpoint_blocks_preflight_and_scoring(
    missing_ticker: str,
    expected_reason: str,
    expected_missing: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = _event().model_copy(update={"ticker": "CIK-0000000001"})
    mapping = multiclass.HU5EventOutcomeMapping(
        accession_number=event.accession_number,
        as_of="2020-06-01",
        snapshot_id="snapshot",
        cik="0000000001",
        observation_ticker=event.ticker,
        components=(
            multiclass.HU5OutcomeComponent(1, "AAA", "m1", "i1"),
            multiclass.HU5OutcomeComponent(2, "AAB", "m2", "i2"),
        ),
    )
    config = EventStudyConfig(
        benchmark_ticker="SPY",
        windows=[EventWindow(start=1, end=2)],
        bootstrap_iterations=100,
    )
    bars = [
        MarketBar(ticker="SPY", date=date(2020, 6, 1), adjusted_close=100),
        MarketBar(ticker="SPY", date=date(2020, 6, 2), adjusted_close=100),
        MarketBar(ticker="SPY", date=date(2020, 6, 3), adjusted_close=110),
        MarketBar(ticker="AAA", date=date(2020, 6, 2), adjusted_close=100),
        MarketBar(ticker="AAA", date=date(2020, 6, 3), adjusted_close=120),
        MarketBar(ticker="AAB", date=date(2020, 6, 2), adjusted_close=200),
        MarketBar(ticker="AAB", date=date(2020, 6, 3), adjusted_close=220),
    ]
    bars = [bar for bar in bars if (bar.ticker, bar.date) != (missing_ticker, date(2020, 6, 3))]
    with pytest.raises(multiclass.HU5MultiClassOutcomeUnavailableError) as preflight_error:
        multiclass.resolve_hu5_multiclass_endpoints(
            [event], bars, config, {event.accession_number: mapping}
        )
    single = event.model_copy(update={"ticker": "AAA", "accession_number": "single"})
    single_mapping = replace(
        mapping,
        accession_number="single",
        observation_ticker="AAA",
        components=mapping.components[:1],
    )
    monkeypatch.setattr(
        multiclass,
        "run_event_study",
        lambda *args, **kwargs: pytest.fail(
            "Scored single-class filings before the endpoint check"
        ),
    )
    with pytest.raises(multiclass.HU5MultiClassOutcomeUnavailableError) as caught:
        multiclass.run_hu5_multiclass_walk_forward_signal_study(
            [single, event],
            bars,
            config,
            WalkForwardConfig(),
            (single_mapping, mapping),
            signal_name="risk_changes",
            dataset_version="test",
            feature_version="test",
            code_sha="test",
        )

    assert len(caught.value.issues) == 1
    assert caught.value.issues == preflight_error.value.issues
    issue = caught.value.issues[0]
    assert issue.accession_number == event.accession_number
    assert issue.window == "1:2"
    assert issue.reason == expected_reason
    assert issue.missing_symbols == expected_missing
