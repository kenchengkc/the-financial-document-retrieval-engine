from datetime import UTC, date, datetime, timedelta

import pytest

from fdre.research.temporal_entailment import BuyerCheck, Passage, verify_acquisition

FILED = datetime(2023, 10, 24, 20, 7, 40, tzinfo=UTC)
CLOSED = date(2023, 10, 13)
BEFORE = CLOSED - timedelta(days=1)
REPORT = Passage("On October 13, 2023, we completed our acquisition of Orbit.", FILED, "report")


def test_event_date_and_publication_time_are_independent() -> None:
    early = FILED - timedelta(seconds=1)
    for by in (BEFORE, CLOSED):
        hidden = verify_acquisition("Orbit", by, early, [REPORT])
        assert hidden.verdict == "unknown"
        assert hidden.citation is None
        assert "October" not in hidden.reason
    assert verify_acquisition("Orbit", BEFORE, FILED, [REPORT]).verdict == "no"
    confirmed = verify_acquisition("Orbit", CLOSED, FILED, [REPORT])
    assert confirmed.verdict == "yes"
    assert confirmed.citation == "report"
    assert verify_acquisition("Orbit", CLOSED, FILED, []).verdict == "unknown"


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, we planned to acquire Orbit.",
        "We expected to close the acquisition of Orbit on October 13, 2023.",
        "We had not completed our acquisition of Orbit on October 13, 2023.",
        "On October 13, 2023, we completed our acquisition of Orbitron.",
        "We acquired Orbit on October 13, 2023, or October 15, 2023.",
        "We acquired Orbit on February 30, 2023.",
        "We acquired Orbit on December 31, 2023.",
    ],
)
def test_unresolved_evidence_cannot_establish_a_closing_date(text: str) -> None:
    result = verify_acquisition("Orbit", CLOSED, FILED, [Passage(text, FILED, "test")])
    assert (result.verdict, result.citation) == ("unknown", None)


def test_paraphrases_agree_but_conflicting_dates_require_abstention() -> None:
    other = Passage("The acquisition of Orbit closed on October 13, 2023.", FILED, "other")
    conflict = Passage("We acquired Orbit on October 12, 2023.", FILED, "conflict")
    assert verify_acquisition("Orbit", CLOSED, FILED, [other]).verdict == "yes"
    assert verify_acquisition("Orbit", BEFORE, FILED, [conflict]).verdict == "yes"
    for ordered in ([conflict, REPORT], [REPORT, conflict]):
        assert verify_acquisition("Orbit", BEFORE, FILED, ordered).verdict == "unknown"
    with pytest.raises(ValueError, match="timezone"):
        verify_acquisition("Orbit", CLOSED, FILED.replace(tzinfo=None), [REPORT])


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, we announced that we had acquired Orbit.",
        "On October 13, 2023, we hadn't completed our acquisition of Orbit.",
        "On October 13, 2023, we acquired Orbit's office building.",
        "On October 13, 2023, we acquired Mars. We previously acquired Orbit.",
        "We acquired Orbit. We opened a new office on October 13, 2023.",
        "We acquired Orbit and announced the news on October 13, 2023.",
        "On October 13, 2023, we acquired shares of Orbit, representing a 5% stake.",
        "On October 13, 2023, we acquired Orbit shares in the open market.",
        "On October 13, 2023, we acquired Mars and signed an agreement to acquire Orbit.",
    ],
)
def test_date_must_describe_the_target_acquisition(text: str) -> None:
    passages = [Passage(text, FILED, "test")]
    assert verify_acquisition("Orbit", CLOSED, FILED, passages).verdict == "unknown"
    assert verify_acquisition("Orbit", CLOSED, FILED, passages, date_only=True).verdict == "yes"


def test_seconds_and_calendar_days_use_the_filing_clock() -> None:
    # The UTC date has advanced, but it is still October 12 in New York.
    early = datetime(2023, 10, 13, 1, 30, tzinfo=UTC)
    future = Passage(REPORT.text, early, "early")
    assert verify_acquisition("Orbit", CLOSED, FILED, [future]).verdict == "unknown"
    with pytest.raises(ValueError, match="timezone"):
        Passage(REPORT.text, FILED.replace(tzinfo=None), "invalid")


@pytest.mark.parametrize("quantity", ["all of the outstanding", "the remaining"])
def test_full_share_purchases_can_establish_a_closing_date(quantity: str) -> None:
    text = f"On October 13, 2023, we completed the acquisition of {quantity} shares of Orbit."
    result = verify_acquisition("Orbit", CLOSED, FILED, [Passage(text, FILED, "filing")])
    assert (result.verdict, result.citation) == ("yes", "filing")


def test_event_classifier_is_independent_of_both_dates() -> None:
    premises = []

    def confirm(masked: str) -> bool:
        premises.append(masked)
        return True

    source = Passage("On October 13, 2023, we bought 100% of Orbit.", FILED, "first")
    earlier = Passage("On October 12, 2023, we bought 100% of Orbit.", FILED, None)
    assert verify_acquisition("Orbit", CLOSED, FILED, [source]).verdict == "unknown"
    for by, passage, verdict in (
        (BEFORE, source, "no"),
        (CLOSED, source, "yes"),
        (BEFORE, earlier, "yes"),
        (CLOSED, earlier, "yes"),
    ):
        result = verify_acquisition("Orbit", by, FILED, [passage], confirm_completion=confirm)
        assert (result.verdict, result.citation) == (verdict, passage.accession)
    assert premises == ["On that date, we bought 100% of Orbit."] * 4
    assert (
        verify_acquisition(
            "Orbit", CLOSED, FILED, [source, earlier], confirm_completion=confirm
        ).verdict
        == "unknown"
    )
    assert (
        verify_acquisition(
            "Orbit", CLOSED, FILED, [REPORT], confirm_completion=lambda _: False
        ).verdict
        == "unknown"
    )


def test_event_classifier_never_reads_ineligible_evidence() -> None:
    def forbidden(_: str) -> bool:
        pytest.fail("ineligible evidence reached the model")

    early = verify_acquisition(
        "Orbit", CLOSED, FILED - timedelta(seconds=1), [REPORT], confirm_completion=forbidden
    )
    assert early.verdict == "unknown" and early.citation is None
    for text in (
        "On October 12, 2023, we signed a definitive agreement to buy Orbit.",
        "On October 12, 2023, we bought a 5% stake in Orbit.",
        "We expect to complete the acquisition of Orbit on October 12, 2023.",
        "We did not acquire Orbit on October 12, 2023.",
        "We bought Orbit on October 12, 2023, or October 15, 2023.",
        "We acquired Orbit. We opened a facility on October 12, 2023.",
        "We acquired Orbit. Integration began on October 12, 2023.",
        "On October 12, 2023, work began. Orbit was acquired earlier.",
        "By October 12, 2023, we had completed the acquisition of Orbit.",
        "As of October 12, 2023, we had acquired Orbit.",
        "We acquired Orbit on or before October 12, 2023.",
        "We acquired Orbit shares in the open market on October 12, 2023.",
        "On October 12, 2023, we acquired shares of Orbit.",
        "We acquired Orbit on 2023-08-10 and opened a facility on October 12, 2023.",
        "On October 12, 2023, we acquired Orbitron.",
        "We acquired Orbit on October 31, 2023.",
        "We bought Orbit last year.",
    ):
        result = verify_acquisition(
            "Orbit", CLOSED, FILED, [Passage(text, FILED, "test")], confirm_completion=forbidden
        )
        assert result.verdict == "unknown" and result.citation is None


@pytest.mark.parametrize(
    "text",
    [
        "Effective October 13, 2023, we completed our acquisition of Orbit.",
        "The closing of the Orbit acquisition occurred on October 13, 2023.",
        "On October 13, 2023, we acquired Orbit subject to purchase price adjustments.",
        "On October 13, 2023, U.S. Holdings acquired Orbit Co. Inc.",
        "The acquisition of Orbit by J. A. Smith closed on October 13, 2023.",
        "On October 13, 2023, upon completion of the acquisition of Orbit, we ran Orbit's work.",
        "On October 13, 2023, we acquired Orbit via a share purchase agreement.",
        "We acquired the remaining 55% interest in Orbit on October 13, 2023.",
        "We acquired Orbit on October 13, 2023, for $10 million.",
        "Orbit was acquired on October 13, 2023 and contributed $5 million in sales.",
    ],
)
def test_revised_reader_accepts_more_exact_closing_statements(text: str) -> None:
    masked = []

    def confirm(passage: str) -> bool:
        masked.append(passage)
        return True

    source = Passage(text, FILED, "report")
    for by, expected in ((BEFORE, "no"), (CLOSED, "yes")):
        result = verify_acquisition(
            "Orbit", by, FILED, [source], confirm_completion=confirm, expanded=True
        )
        assert (result.verdict, result.event_date, result.citation) == (expected, CLOSED, "report")
    assert masked == [text.replace("October 13, 2023", "that date")] * 2


@pytest.mark.parametrize(
    "text",
    [
        "We bought a 55% interest in Orbit on October 13, 2023.",
        "On October 13, 2023, we completed the acquisition of Orbit's office.",
        "On October 13, 2023, we completed the acquisition of Orbit shares.",
        "Effective October 13, 2023, we signed a share purchase agreement to acquire Orbit.",
        "On October 13, 2023, we acquired a 5% stake in Orbit via a share purchase agreement.",
        "We agreed to buy the remaining 55% interest in Orbit on October 13, 2023.",
        "We acquired Orbit. Integration started on October 13, 2023.",
        "We acquired Orbit on October 13, 2023, or in the next quarter.",
        "We acquired Orbit on October 13, 2023, for $1 million, subject to approval.",
        "We sold Orbit, which we acquired in 2020, on October 13, 2023, for $10 million.",
        "We acquired Summit on October 13, 2023, for Orbit.",
        "On October 13, 2023, we expanded our partnership with Orbit.",
        "We acquired Orbit by October 13, 2023.",
    ],
)
def test_revised_reader_still_rejects_ambiguous_closings(text: str) -> None:
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        [Passage(text, FILED, "report")],
        confirm_completion=lambda _: pytest.fail("ineligible evidence reached the classifier"),
        expanded=True,
    )
    assert (result.verdict, result.event_date, result.citation) == ("unknown", None, None)


def scoped(
    text: str,
    *,
    buyer: str = "Summit",
    target: str = "Orbit",
    check: BuyerCheck = BuyerCheck.TRANSACTION,
) -> str:
    def confirm(masked: str) -> bool:
        assert masked == text.replace("October 13, 2023", "that date")
        return True

    return verify_acquisition(
        target,
        CLOSED,
        FILED,
        [Passage(text, FILED, "filing")],
        confirm_completion=confirm,
        scoped_buyer=buyer,
        buyer_check=check,
    ).verdict


@pytest.mark.parametrize(
    "text",
    [
        "Orbit, which we acquired on October 13, 2023, operates in Europe.",
        "Orbit, which Summit bought on October 13, 2023, opened a factory.",
        "Orbit, which was acquired by Summit on October 13, 2023, owns a bank.",
        "On October 13, 2023, Orbit merged into Summit.",
        "Orbit merged with and into Summit on October 13, 2023.",
        "On October 13, 2023 (the “Effective Date”), Orion Holdings (“Orbit”) merged into Summit.",
        "On October 13, 2023, we bought all shares of Orbit that we did not already own.",
        "On October 13, 2023, we acquired the remaining interests in Orbit we did not own.",
    ],
)
def test_scoped_reader_keeps_the_masked_filing_for_classification(text: str) -> None:
    assert scoped(text) == "yes"


@pytest.mark.parametrize("action", ["Merger with", "Acquisition of"])
def test_filing_heading_can_resolve_a_shorter_name_in_the_closing_sentence(action: str) -> None:
    text = (
        f"{action} Lunar Robotics, Inc. On October 13, 2023, "
        f"we completed our {action.lower()} Lunar."
    )
    assert scoped(text, target="Lunar Robotics") == "yes"
    assert scoped(text.replace("Lunar.", "Lunar Energy."), target="Lunar Robotics") == "unknown"
    assert scoped(text.replace("completed", "anticipated"), target="Lunar Robotics") == "unknown"


@pytest.mark.parametrize(
    "text",
    [
        "Orbit, which another buyer acquired on October 13, 2023, serves Europe.",
        "Orbit, which we acquired on October 13, 2023, subject to approval, serves Europe.",
        "Orbit, which we planned to buy on October 13, 2023, serves Europe.",
        "Orbit, which we bought last year, opened a plant on October 13, 2023, in Rome.",
        "Orbit, which we acquired on October 13, 2023, or the following week, serves Europe.",
        "Orbit, which we acquired on October 13, 2023, was sold on November 8, 2023.",
        "Orbit, which we bought on October 13, 2023, at the latest, serves Europe.",
        "On October 13, 2023, we confirmed that Acme Holdings (“Orbit”) merged into Summit.",
        "On October 13, 2023, Summit merged into Orbit.",
        "On October 13, 2023, Orbit merged into Summit Holdings.",
        "On October 13, 2023, Orbit shares merged into Summit.",
        "On October 13, 2023, Orbit agreed to be merged into Summit.",
        "On October 13, 2023, Orbit merged into a subsidiary of Summit.",
        "On October 13, 2023, we did not acquire all shares of Orbit that we did not own.",
        "On October 13, 2023, we acquired some shares of Orbit that we did not own.",
        "On October 13, 2023, we acquired all shares of Orbit that we did not own, except two.",
        "On October 13, 2023, we bought all shares of Orbit we did not own, or the next day.",
        "On October 13, 2023, we acquired 5% of the interests in Orbit we did not own.",
        "On October 13, 2023, we acquired all shares of Orbit that we did not own, pending review.",
        "We held the shares of Orbit that we did not acquire on October 13, 2023.",
        "We did not close the acquisition of Orbit. On October 13, 2023, we acquired Atlas.",
    ],
)
def test_scoped_reader_rejects_ambiguous_roles_dates_and_ownership(text: str) -> None:
    assert scoped(text) == "unknown"


def test_scoped_date_moves_across_months_without_changing_the_event() -> None:
    def purchase(day: str) -> Passage:
        return Passage(f"On {day}, Orbit merged into Summit.", FILED, "filing")

    september = purchase("September 30, 2023")
    october = purchase("October 1, 2023")
    seen = []

    def confirm(text: str) -> bool:
        seen.append(text)
        return True

    for evidence, cutoff, expected in [
        ([october], FILED - timedelta(seconds=1), "unknown"),
        ([purchase("October 25, 2023")], FILED, "unknown"),
        ([october], FILED, "no"),
        ([september], FILED, "yes"),
        ([september, october], FILED, "unknown"),
    ]:
        result = verify_acquisition(
            "Orbit",
            date(2023, 9, 30),
            cutoff,
            evidence,
            confirm_completion=confirm,
            scoped_buyer="Summit",
        )
        assert result.verdict == expected
        assert result.citation == (None if expected == "unknown" else "filing")
    assert seen == ["On that date, Orbit merged into Summit."] * 4


def test_scoped_reader_never_confirms_a_deal_on_its_own() -> None:
    passage = Passage("On October 13, 2023, Orbit merged into Summit.", FILED, "source")
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        [passage],
        confirm_completion=lambda _: False,
        scoped_buyer="Summit",
    )
    assert result.verdict == "unknown" and result.citation is None
    with pytest.raises(ValueError, match="classifier"):
        verify_acquisition("Orbit", CLOSED, FILED, [passage], scoped_buyer="Summit")


@pytest.mark.parametrize(
    "clause",
    [
        "Orbit was acquired from Summit.",
        "Delta acquired Orbit from Summit for $2 million.",
        "Orbit was acquired by Delta from Summit.",
        "Orbit was acquired from Summit by Delta.",
        "Delta acquired from Summit all the shares of Orbit.",
        "Delta completed its acquisition of Orbit from Summit.",
        "Orbit was bought from us.",
        "Orbit was acquired from the Company.",
        "Delta acquired Orbit FROM SUMMIT, Inc.",
        "Orbit was acquired directly from Summit.",
        "Orbit was acquired from Summit LLC for cash.",
        "Delta acquired Orbit, Inc. from Summit.",
        "Orbit was acquired from Summit pursuant to a stock purchase agreement.",
        "Delta acquired all shares of Orbit from Summit.",
    ],
)
def test_seller_cannot_establish_a_purchase_even_if_the_model_would_agree(clause: str) -> None:
    passage = Passage(f"Effective October 13, 2023, {clause}", FILED, "filing")
    for by in (BEFORE, CLOSED):
        result = verify_acquisition(
            "Orbit",
            by,
            FILED,
            [passage],
            scoped_buyer="Summit",
            confirm_completion=lambda _: pytest.fail("seller reached the model"),
        )
        assert (result.verdict, result.citation, result.event_date) == ("unknown", None, None)


@pytest.mark.parametrize(
    "clause",
    [
        "we acquired Orbit from Delta.",
        "Summit acquired Orbit from Summit Energy.",
        "Orbit was acquired by Summit from Delta.",
        "Orbit was acquired from Delta by Summit.",
        "we acquired from Delta all the shares of Orbit.",
        "we acquired Orbit with financing from Summit.",
        "we acquired Orbit from US Holdings.",
        "we acquired Orbit from Summit and Partners.",
        "we acquired Orbit from Summit Orbit Holdings.",
        "we acquired Orbit and received funding for Orbit from Summit.",
    ],
)
def test_other_sellers_and_unrelated_sources_do_not_block_a_purchase(clause: str) -> None:
    assert scoped(f"On October 13, 2023, {clause}") == "yes"


def test_acquired_by_and_from_preserve_the_filing_and_closing_boundaries() -> None:
    def report(role: str) -> Passage:
        text = f"Effective October 13, 2023, Prasswick Valves was acquired {role} Cemlorn Group."
        return Passage(text, FILED, role)

    for cutoff, deadline, expected in [
        (FILED - timedelta(seconds=1), CLOSED, "unknown"),
        (FILED, BEFORE, "no"),
        (FILED, CLOSED, "yes"),
    ]:
        result = verify_acquisition(
            "Prasswick Valves",
            deadline,
            cutoff,
            [report("from"), report("by")],
            scoped_buyer="Cemlorn Group",
            confirm_completion=lambda _: True,
        )
        assert result.verdict == expected
        assert result.citation == (None if expected == "unknown" else "by")
        assert result.event_date == (None if expected == "unknown" else CLOSED)


@pytest.mark.parametrize(
    "clause",
    [
        "Summit received payment in full when Delta bought Orbit.",
        "we received cash after we acquired Orbit in 2022.",
        "Summit received a refund after it acquired Orbit.",
        "Delta acquired Orbit and paid Summit $6 million.",
        "Summit was paid when Delta acquired Orbit.",
        "Orbit was acquired by Delta and the proceeds were paid to Summit.",
        "Payment was received by Summit when Delta acquired Orbit.",
        "We received the cash proceeds after Delta bought Orbit.",
        "The Company received $5 million when Delta completed its acquisition of Orbit.",
        "Delta paid us for Orbit when it completed the acquisition.",
        "Summit received consideration when Orbit was acquired.",
        "Summit received payment when Summit Energy bought Orbit.",
        "Summit received payment in full when North Summit bought Orbit.",
        "Summit received total consideration of $5 million when Delta bought Orbit.",
        "Summit received gross proceeds when Delta bought Orbit.",
        "Summit received the purchase price when Delta bought Orbit.",
        "Delta paid $6 million to Summit when it acquired Orbit.",
        "Summit received payment from Delta when it bought Orbit.",
        "Summit received payment when Orbit was acquired by Summit Energy.",
        "Summit received cash when Delta acquired Orbit and Summit bought Nova.",
    ],
)
def test_payment_recipient_is_not_evidence_of_a_purchase(clause: str) -> None:
    source = Passage(f"On October 13, 2023, {clause}", FILED, "report")
    for deadline in (BEFORE, CLOSED):
        result = verify_acquisition(
            "Orbit",
            deadline,
            FILED,
            [source],
            scoped_buyer="Summit",
            confirm_completion=lambda _: pytest.fail("payment recipient reached the model"),
        )
        assert (result.verdict, result.citation, result.event_date) == ("unknown", None, None)


@pytest.mark.parametrize(
    "clause",
    [
        "Delta received payment in full when Summit bought Orbit.",
        "we acquired Orbit and paid Delta $6 million.",
        "the Company received a rebate when it acquired Orbit.",
        "Summit received financing and acquired Orbit.",
        "Summit received $6 million in financing and acquired Orbit.",
        "Summit received a cash rebate when it bought Orbit.",
        "Summit received a refund when it acquired all of the outstanding shares of Orbit.",
        "We received a refund when Orbit, Inc. was acquired by us.",
        "Summit received a refund when Summit acquired Orbit.",
        "Orbit was acquired by Summit, which received a refund.",
        "we received cash when we completed our acquisition of Orbit.",
        "Summit received cash when the acquisition of Orbit by Summit was completed.",
        "we received the funds when Orbit was acquired by us.",
        "Summit acquired Orbit for a cash payment of $20 million.",
        "Summit acquired Orbit, net of cash received.",
        "we acquired Orbit and received cash after closing.",
        "Summit Energy received payment when Summit acquired Orbit.",
    ],
)
def test_paying_or_receiving_money_does_not_disqualify_a_buyer(clause: str) -> None:
    assert scoped(f"On October 13, 2023, {clause}") == "yes"


def test_payment_recipient_cannot_supply_or_displace_the_closing_date() -> None:
    purchase = Passage(
        "Carvellan Forge received payment in full when Belmorren Rail bought Tarnoss Axles "
        "on October 13, 2023.",
        FILED,
        "purchase",
    )
    receipt = Passage(
        "Belmorren Rail received payment in full when Carvellan Forge bought Tarnoss Axles "
        "on October 12, 2023.",
        FILED - timedelta(seconds=1),
        "receipt",
    )
    for cutoff, by, expected in [
        (receipt.available_at, BEFORE, "unknown"),
        (FILED, BEFORE, "no"),
        (FILED, CLOSED, "yes"),
    ]:
        result = verify_acquisition(
            "Tarnoss Axles",
            by,
            cutoff,
            [purchase, receipt],
            scoped_buyer="Belmorren Rail",
            confirm_completion=lambda _: True,
        )
        assert result.verdict == expected
        assert result.citation == (None if expected == "unknown" else "purchase")
        assert result.event_date == (None if expected == "unknown" else CLOSED)


def test_date_on_purchase_can_precede_the_payment_date() -> None:
    assert scoped("We received cash after we acquired Orbit on October 13, 2023.") == "yes"


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, we purchased Orbit.",
        "The Company purchased Orbit on October 13, 2023.",
        "Effective October 13, 2023, Summit purchased all of the shares of Orbit.",
        "On October 13, 2023, Summit took ownership of Orbit.",
        "At the October 13, 2023 closing, Summit purchased Orbit and paid Delta.",
        "The company purchased Orbit for cash on October 13, 2023.",
        "On October 13, 2023, we purchased Orbit for $8 million.",
        "We purchased Orbit on October 13, 2023 for $5.5 million in cash.",
        "On October 13, 2023, Summit purchased all of the issued and outstanding shares of Orbit.",
        "Summit acquired Orbit effective October 13, 2023, and the seller received cash.",
        "On October 13, 2023, Delta sold Orbit to Summit.",
        "Delta sold Orbit to Summit on October 13, 2023.",
        "Orbit was sold by Delta to Summit on October 13, 2023.",
        "Every share of Orbit was sold to us on October 13, 2023.",
        "On October 13, 2023, Orbit was sold to us and the former owner received cash.",
        "Orbit was purchased by Summit on October 13, 2023 and its agent wired the funds.",
        "All shares of Orbit were transferred to the Company on October 13, 2023.",
        "Ownership of Orbit was conveyed to Summit on October 13, 2023.",
        "Orbit was purchased from Delta by Summit on October 13, 2023.",
        "The acquisition of Orbit by Summit closed on October 13, 2023, with cash paid to Delta.",
        "Delta received cash when Summit purchased Orbit on October 13, 2023.",
        "Orbit was acquired by Summit on October 13, 2023 and Delta collected the proceeds.",
    ],
)
def test_dated_ownership_transfer_keeps_the_whole_model_input_and_date_order(text: str) -> None:
    seen = []

    def confirm(masked: str) -> bool:
        seen.append(masked)
        return True

    for by, cutoff, day, expected in [
        (CLOSED, FILED - timedelta(seconds=1), CLOSED, "unknown"),
        (BEFORE, FILED, CLOSED, "no"),
        (CLOSED, FILED, CLOSED, "yes"),
        (BEFORE, FILED, BEFORE, "yes"),
    ]:
        passage = Passage(text.replace("13,", f"{day.day},"), FILED, "source")
        decision = verify_acquisition(
            "Orbit", by, cutoff, [passage], confirm_completion=confirm, scoped_buyer="Summit"
        )
        assert decision.verdict == expected
        assert decision.citation == (None if expected == "unknown" else "source")
        assert decision.event_date == (None if expected == "unknown" else day)
    assert seen == [text.replace("October 13, 2023", "that date")] * 3


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, Summit sold Orbit to Delta.",
        "Orbit was sold by Summit to Delta on October 13, 2023.",
        "Delta sold Orbit to Summit Energy on October 13, 2023.",
        "We sold Orbit to Summit on October 13, 2023.",
        "On October 13, 2023, Delta purchased Orbit and paid Summit.",
        "Orbit was purchased from Summit by Delta on October 13, 2023.",
        "Ownership of Orbit was transferred to Summit's subsidiary on October 13, 2023.",
        "North Summit purchased Orbit on October 13, 2023.",
        "Summit purchased Orbit Energy on October 13, 2023.",
        "On October 13, 2023, Summit purchased Orbit shares.",
        "Summit purchased some of the shares of Orbit on October 13, 2023.",
        "Shares of Orbit were sold to Summit on October 13, 2023.",
        "On October 13, 2023, we purchased 30% of Orbit.",
        "We purchased Orbit by October 13, 2023.",
        "On October 13, 2023, we paid for Orbit, which we purchased in March.",
        "We purchased Orbit and paid Delta on October 13, 2023.",
        "We purchased Orbit last year when Delta received cash on October 13, 2023.",
        "Summit purchased Orbit on October 13, 2023, subject to regulatory approval.",
        "Summit purchased Orbit on October 13, 2023 or the next day.",
        "On October 13, 2023, Delta released cash held since 2020 when Summit purchased Orbit.",
        "On October 13, 2023, Summit purchased Orbit and Delta bonds for cash.",
        "On October 13, 2023, Summit purchased Orbit and Delta shares with proceeds received.",
        "On October 13, 2023, Delta released funds deposited in March when Summit purchased Orbit.",
        "Summit purchased Orbit on October 13, 2023, with cash and title deferred until next year.",
        "On October 13, 2023, Summit purchased Orbit after Delta received cash.",
        "We purchased Orbit and the seller was paid on October 13, 2023.",
        "On October 13, 2023, Summit purchased Orbit and paid Delta for a minority stake.",
        "Summit purchased Orbit on October 13, 2023 and paid for an option to acquire it later.",
        "On October 13, 2023, Summit purchased Orbit and Delta bonds and paid in cash.",
        "On October 13, 2023, Delta sold Orbit to Summit and Partners and received payment.",
        "On October 13, 2023, Delta said it sold Orbit to Summit.",
        "On October 13, 2023, Delta sold Orbit to Summit if its board approved.",
        "A planned closing occurred when Summit purchased Orbit on October 13, 2023.",
        "The Company did not purchase Orbit on October 13, 2023.",
        "Summit signed an agreement to purchase Orbit on October 13, 2023.",
    ],
)
def test_transfer_requires_a_dated_whole_purchase_by_the_named_buyer(text: str) -> None:
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        [Passage(text, FILED, "report")],
        scoped_buyer="Summit",
        confirm_completion=lambda _: pytest.fail("unverified transfer reached the model"),
    )
    assert (result.verdict, result.event_date, result.citation) == ("unknown", None, None)


@pytest.mark.parametrize(("count", "supported"), [(1, False), (2, True)])
def test_dated_transfer_cannot_override_the_model_or_conflicting_evidence(
    count: int, supported: bool
) -> None:
    sales = [
        Passage(f"Delta sold Orbit to Summit on October {day}, 2023.", FILED, str(day))
        for day in (12, 13)
    ]
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        sales[:count],
        scoped_buyer="Summit",
        confirm_completion=lambda _: supported,
    )
    assert result.verdict == "unknown" and result.citation is None


def ownership_reader(text: str, *, target: str = "Orbit") -> str:
    return scoped(text, target=target, check=BuyerCheck.OWNERSHIP)


@pytest.mark.parametrize(
    "phrase",
    [
        "all the outstanding equity interests in Orbit",
        "all of the outstanding shares of capital stock of Orbit",
        "all of the issued and outstanding capital stock of Orbit, Inc.",
        "all membership interests of Orbit LLC for approximately $8 million",
        "all outstanding equity securities of Orbit",
        "all the common shares of Orbit, Ltd. (“Orbit”)",
        "100% of the equity of Orbit plc",
        "all outstanding stock of Orbit, a Delaware corporation",
        "Orbit, a privately held company",
    ],
)
def test_complete_equity_purchases_keep_the_price_and_name_for_the_model(phrase: str) -> None:
    assert ownership_reader(f"On October 13, 2023, we purchased {phrase}.") == "yes"


@pytest.mark.parametrize(
    "phrase",
    [
        "the machinery of Orbit",
        "the issued bonds of Orbit",
        "all the issued bonds of Orbit",
        "all the debt securities of Orbit",
        "the working capital of Orbit",
        "all of the patents of Orbit",
        "the patents of Orbit",
        "an option to acquire all the stock of Orbit",
        "an option on the remaining interests in Orbit",
        "the outstanding warrants of Orbit",
    ],
)
def test_buying_property_or_rights_is_not_buying_the_company(phrase: str) -> None:
    assert ownership_reader(f"On October 13, 2023, Summit bought {phrase}.") == "unknown"


def test_installment_date_cannot_replace_the_purchase_date() -> None:
    payment = "Summit acquired Orbit and later paid the balance on October 13, 2023."
    acquisition = "Summit acquired Orbit on October 13, 2023 and later paid the balance."
    assert ownership_reader(payment) == "unknown"
    assert (
        ownership_reader(
            "Summit acquired all issued and outstanding shares of Orbit "
            "and later paid the balance on October 13, 2023."
        )
        == "unknown"
    )
    assert ownership_reader(acquisition) == "yes"


def test_option_veto_is_local_to_the_purchase_object() -> None:
    assert (
        ownership_reader(
            "On October 13, 2023, Summit acquired Orbit and purchased an option to buy Delta."
        )
        == "yes"
    )
    assert (
        ownership_reader(
            "On October 13, 2023, Summit acquired Option Systems.", target="Option Systems"
        )
        == "yes"
    )


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, Summit bought all of the inventory of Orbit.",
        "Summit acquired the distribution network of Orbit on October 13, 2023.",
        "On October 13, 2023, Summit bought the outstanding notes of Orbit.",
        "On October 13, 2023, Summit bought an option on all shares of Orbit.",
        "On October 13, 2023, Summit acquired the exclusive right to buy Orbit.",
        "On October 13, 2023, Summit acquired a lien on all of the shares of Orbit.",
        "The equity in Orbit was pledged to Summit under a loan completed on October 13, 2023.",
        "Summit acquired Orbit and later paid the balance on October 13, 2023.",
        "Summit acquired Orbit, then made the final payment on October 13, 2023.",
        "Summit acquired Orbit and the seller received the proceeds on October 13, 2023.",
        "On October 13, 2023, Summit paid the balance for Orbit, which it acquired earlier.",
        "On October 13, 2023, we paid for Orbit, which we acquired months earlier.",
        "On October 13, 2023, we paid for Orbit, which we had acquired in March.",
    ],
)
def test_other_transactions_do_not_establish_a_closing(text: str) -> None:
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        [Passage(text, FILED, "filing")],
        scoped_buyer="Summit",
        confirm_completion=lambda _: pytest.fail("unrelated event reached the classifier"),
    )
    assert (result.verdict, result.event_date, result.citation) == ("unknown", None, None)


@pytest.mark.parametrize(
    "clause",
    [
        "we acquired substantially all of the assets and liabilities of Orbit through a subsidiary",
        "we acquired all the operating assets of Orbit",
        "we acquired all of the outstanding equity and voting rights in Orbit",
        "we acquired all the shares and options of Orbit",
        "Summit acquired the remaining interests in Orbit and paid cash",
        "Summit acquired Orbit and later paid the balance",
        "Summit acquired Orbit and purchased an option to acquire another company",
        "we acquired all outstanding shares of Orbit with a loan secured by our property",
    ],
)
def test_business_transfers_can_include_financing_and_other_payments(clause: str) -> None:
    assert scoped(f"On October 13, 2023, {clause}.") == "yes"


def test_payment_date_cannot_override_a_separately_disclosed_closing() -> None:
    payment = Passage("We acquired Orbit and paid the balance on October 13, 2023.", FILED, "cash")
    closing = Passage("We acquired Orbit on October 12, 2023.", FILED, "closing")
    result = verify_acquisition(
        "Orbit",
        BEFORE,
        FILED,
        [payment, closing],
        scoped_buyer="Summit",
        confirm_completion=lambda _: True,
    )
    assert (result.verdict, result.event_date, result.citation) == ("yes", BEFORE, "closing")


@pytest.mark.parametrize(
    "text",
    [
        "We closed our acquisition of the distribution rights to Orbit on October 13, 2023.",
        "On October 13, 2023, we acquired a license for Delta and bought Orbit.",
        "On October 13, 2023, we received financing and acquired Orbit after regulatory approval.",
    ],
)
def test_separate_financing_and_completed_product_acquisitions_remain_eligible(text: str) -> None:
    assert scoped(text) == "yes"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("On October 13, 2023, all of the notes of Orbit were bought by Summit.", "unknown"),
        ("On October 13, 2023, Summit completed the acquisition of the notes of Orbit.", "unknown"),
        ("Orbit was acquired by Summit and the balance was paid on October 13, 2023.", "unknown"),
        ("On October 13, 2023, we paid for Orbit, which we acquired last year.", "unknown"),
        (
            "On October 13, 2023, we exercised our option to buy Orbit and completed the deal.",
            "yes",
        ),
        ("On October 13, 2023, we acquired Orbit and paid off a lien on Orbit.", "yes"),
        (
            "On October 13, 2023, we paid cash and completed the previously announced "
            "acquisition of Orbit.",
            "yes",
        ),
        (
            "The acquisition of Orbit by Summit, paid for in cash, "
            "was completed on October 13, 2023.",
            "yes",
        ),
        ("On October 13, 2023, we acquired all of the business and assets of Orbit.", "yes"),
        (
            "On October 13, 2023, we acquired all of the outstanding membership units of Orbit.",
            "yes",
        ),
    ],
)
def test_scope_follows_the_purchase_across_different_sentence_structures(
    text: str, expected: str
) -> None:
    assert scoped(text, check=BuyerCheck.TRANSFER) == "yes"
    assert scoped(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, Summit acquired all the warehouses owned by Orbit.",
        "On October 13, 2023, we bought 100% of the loans held by Orbit.",
        "Summit acquired a plant from Orbit on October 13, 2023.",
        "Our acquisition of the fleet operated by Orbit closed on October 13, 2023.",
        "On October 13, 2023, we acquired 1,000 acres owned by Orbit.",
        "On October 13, 2023, we acquired all the notes issued by Orbit.",
        "The financing for our acquisition of Orbit closed on October 13, 2023.",
        "The right of first refusal on all shares of Orbit was acquired on October 13, 2023.",
        "On October 13, 2023, the depots belonging to Orbit were acquired by Summit.",
        "Summit bought a right of first offer on all shares of Orbit on October 13, 2023.",
        "On October 13, 2023, we acquired a right of first refusal over the stock of Orbit.",
        "On October 13, 2023, we acquired the exclusive right to bid for Orbit.",
        "On October 13, 2023, we completed the final payment for our acquisition of Orbit.",
        "Summit closed the financing for its purchase of Orbit on October 13, 2023.",
        "Payment for the acquisition of Orbit was completed on October 13, 2023.",
        "On October 13, 2023, we completed payment for the acquisition of Orbit, "
        "which closed last year.",
        "On October 13, 2023, the acquisition of Orbit was paid for in full.",
    ],
)
def test_related_transactions_cannot_supply_a_closing(text: str) -> None:
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        [Passage(text, FILED, "deal")],
        scoped_buyer="Summit",
        confirm_completion=lambda _: pytest.fail("related transaction reached the classifier"),
    )
    assert (result.verdict, result.event_date, result.citation) == ("unknown", None, None)


@pytest.mark.parametrize(
    "text",
    [
        "Summit acquired Orbit from Delta on October 13, 2023.",
        "On October 13, 2023, we acquired Orbit, previously owned by Delta.",
        "On October 13, 2023, after we exercised our right of first refusal, "
        "Orbit was acquired by Summit.",
        "On October 13, 2023, we completed financing for our purchase of Orbit "
        "and acquired all shares of Orbit.",
        "On October 13, 2023, we acquired all outstanding shares issued by Orbit.",
        "On October 13, 2023, we acquired all the shares and voting rights of Orbit.",
        "On October 13, 2023, we acquired 100% of the common stock issued by Orbit.",
        "On October 13, 2023, we closed our acquisition of distribution rights for Orbit.",
        "On October 13, 2023, we completed financing for Orbit and bought Orbit.",
        "On October 13, 2023, we closed financing for our purchase of Orbit, then bought Orbit.",
        "On October 13, 2023, we acquired all the shares of Orbit held by Delta.",
        "On October 13, 2023, we exercised our right of first refusal and bought Orbit.",
        "On October 13, 2023, Summit acquired Orbit and its contract rights.",
        "On October 13, 2023, we completed payment and acquired Orbit.",
        "On October 13, 2023, we completed the acquisition of Orbit for a cash payment.",
        "The acquisition of Orbit, financed by Delta, closed on October 13, 2023.",
        "We completed the financing and acquired Orbit on October 13, 2023.",
        "The funds were used for the acquisition of Orbit, which closed on October 13, 2023.",
    ],
)
def test_independent_purchase_survives_other_transaction_details(text: str) -> None:
    assert scoped(text) == "yes"
