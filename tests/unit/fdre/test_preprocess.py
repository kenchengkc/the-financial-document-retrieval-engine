from datetime import date

from fdre.retrieval.preprocess import (
    CompanyReference,
    _company_reference_index,
    preprocess_query,
)
from fdre.retrieval.query import SearchFilters

COMPANIES = [
    CompanyReference(ticker="AAPL", name="Apple Inc."),
    CompanyReference(ticker="MSFT", name="Microsoft Corporation"),
    CompanyReference(ticker="NVDA", name="NVIDIA Corporation"),
    CompanyReference(ticker="ON", name="ON Semiconductor Corporation"),
    CompanyReference(ticker="PPL", name="PPL Corporation"),
    CompanyReference(ticker="TEL", name="TE Connectivity plc"),
]


def test_preprocess_reuses_derived_company_reference_index() -> None:
    _company_reference_index.cache_clear()

    preprocess_query("AAPL gross margin trend", companies=COMPANIES)
    first = _company_reference_index.cache_info()
    preprocess_query("What changed in Apple's risk factors?", companies=COMPANIES)
    second = _company_reference_index.cache_info()

    assert first.misses == 1
    assert second.misses == 1
    assert second.hits == 1


def test_company_reference_index_changes_with_catalog() -> None:
    _company_reference_index.cache_clear()

    preprocess_query("AAPL gross margin trend", companies=COMPANIES)
    preprocess_query(
        "What did META report?",
        companies=[*COMPANIES, CompanyReference(ticker="META", name="Meta Platforms, Inc.")],
    )

    assert _company_reference_index.cache_info().misses == 2


def test_preprocess_expands_ticker_to_company_name() -> None:
    result = preprocess_query("AAPL gross margin trend", companies=COMPANIES)
    assert result.filters.tickers == ["AAPL"]
    # one rewrite spells out the issuer name so ticker-only queries still match
    assert any("Apple Inc." in variant for variant in result.rewritten_queries)


def test_share_class_is_part_of_the_ticker() -> None:
    companies = [
        *COMPANIES,
        CompanyReference("A", "Agilent Technologies"),
        CompanyReference("BRK-A", "Berkshire Hathaway"),
        CompanyReference("BF-A", "Brown-Forman"),
        CompanyReference("BRK.B", "Berkshire Hathaway"),
        CompanyReference("GM", "General Motors"),
        CompanyReference("F", "Ford Motor Company"),
    ]
    for question, expected in (
        ("What did Berkshire Hathaway (BRK-A) earn?", ["BRK-A"]),
        ("Read the 10-K for BRK.A.", ["BRK-A"]),
        ("Read the 10-K for BRK-B.", ["BRK.B"]),
        ("Compare BF-A and MSFT", ["BF-A", "MSFT"]),
        ("Compare BRK-A and A", ["A", "BRK-A"]),
        ("AAPL-MSFT comparison", ["AAPL", "MSFT"]),
        ("GM-F comparison", ["F", "GM"]),
        ("ZZA-A earnings", []),
        ("Does U.S. demand affect A?", ["A"]),
    ):
        assert preprocess_query(question, companies=companies).filters.tickers == expected


def test_preprocess_resolves_company_section_and_form() -> None:
    result = preprocess_query(
        "What changed in Apple's risk factors in the annual report?",
        companies=COMPANIES,
    )
    assert result.filters.tickers == ["AAPL"]
    assert result.filters.sections == ["Risk Factors"]
    assert result.filters.form_types == ["10-K"]
    assert len(result.rewritten_queries) >= 2


def test_preprocess_routes_table_and_financial_fact_queries() -> None:
    table = preprocess_query(
        "Find the table showing Nvidia segment revenue",
        companies=COMPANIES,
    )
    comparison = preprocess_query(
        "Compare Microsoft revenue growth with cloud demand commentary",
        companies=COMPANIES,
    )
    assert table.filters.tickers == ["NVDA"]
    assert table.filters.element_types == ["table"]
    assert "tables" in table.routes
    assert comparison.filters.tickers == ["MSFT"]
    assert "financial_facts" in comparison.routes


def test_preprocess_routes_earnings_queries_without_forcing_table_filter() -> None:
    result = preprocess_query(
        "What did META report for earnings last quarter?",
        companies=[*COMPANIES, CompanyReference(ticker="META", name="Meta Platforms, Inc.")],
    )

    assert result.filters.tickers == ["META"]
    assert result.filters.form_types == ["10-Q"]
    assert result.filters.element_types == []
    assert result.routes == ["text", "tables", "financial_facts"]


def test_preprocess_does_not_match_company_names_inside_words() -> None:
    result = preprocess_query(
        "What did Apple say about supply chain risk in its latest 10-K?",
        companies=COMPANIES,
    )

    assert result.filters.tickers == ["AAPL"]


def test_preprocess_does_not_scope_common_principal_language_to_pfg() -> None:
    companies = [
        *COMPANIES,
        CompanyReference(ticker="PFG", name="Principal Financial Group, Inc."),
    ]

    result = preprocess_query(
        "Which companies describe their principal markets and distribution channels?",
        companies=companies,
    )

    assert result.filters.tickers == []


def test_preprocess_still_resolves_unambiguous_principal_financial_name() -> None:
    companies = [
        *COMPANIES,
        CompanyReference(ticker="PFG", name="Principal Financial Group, Inc."),
    ]

    result = preprocess_query(
        "What did Principal Financial say about retirement demand?",
        companies=companies,
    )

    assert result.filters.tickers == ["PFG"]


def test_preprocess_does_not_infer_controls_section_from_export_controls() -> None:
    result = preprocess_query(
        "Which companies discuss export controls and trade restrictions?",
        companies=COMPANIES,
    )

    assert result.filters.sections == []


def test_preprocess_still_resolves_explicit_controls_section_language() -> None:
    result = preprocess_query(
        "What changed in Apple's controls and procedures?",
        companies=COMPANIES,
    )

    assert result.filters.tickers == ["AAPL"]
    assert result.filters.sections == ["Controls and Procedures"]


def test_preprocess_does_not_infer_business_section_from_ordinary_business_word() -> None:
    result = preprocess_query(
        "Which companies discuss regulation and government oversight of the business?",
        companies=COMPANIES,
    )

    assert result.filters.sections == []


def test_preprocess_still_resolves_explicit_business_section_language() -> None:
    section = preprocess_query(
        "What did Apple disclose in the Business section?",
        companies=COMPANIES,
    )
    item = preprocess_query(
        "What did Apple disclose in Item 1?",
        companies=COMPANIES,
    )

    assert section.filters.tickers == ["AAPL"]
    assert section.filters.sections == ["Business"]
    assert item.filters.tickers == ["AAPL"]
    assert item.filters.sections == ["Business"]


def test_preprocess_leaves_cross_sectional_theme_queries_unfiltered() -> None:
    result = preprocess_query(
        "Which companies mention data center power constraints?",
        companies=COMPANIES,
    )

    assert result.filters.tickers == []
    assert result.rewritten_queries == [
        "Which companies mention data center power constraints?"
    ]


def test_common_modifiers_and_product_codes_do_not_expand_issuer_scope() -> None:
    companies = [
        *COMPANIES,
        CompanyReference(ticker="AMD", name="Advanced Micro Devices Inc"),
        CompanyReference(ticker="FICO", name="Fair Isaac Corporation"),
        CompanyReference(ticker="EA", name="Electronic Arts Inc"),
        CompanyReference(ticker="BSX", name="Boston Scientific"),
        CompanyReference(ticker="T", name="AT&T Inc"),
    ]
    result = preprocess_query(
        "NVDA advanced chips, electronic sales and fair value of the T-7A program in Boston",
        companies=companies,
    )
    assert result.filters.tickers == ["NVDA"]
    explicit = preprocess_query(
        "T, Advanced Micro Devices, Fair Isaac, Electronic Arts and Boston Scientific",
        companies=companies,
    )
    assert explicit.filters.tickers == ["AMD", "BSX", "EA", "FICO", "T"]


def test_preprocess_keeps_finance_expansion_for_ticker_queries() -> None:
    result = preprocess_query("AAPL gross margin trend", companies=COMPANIES)

    assert any(
        "SEC filing financial results" in variant for variant in result.rewritten_queries
    )


def test_preprocess_converts_explicit_years_to_filing_date_bounds() -> None:
    result = preprocess_query(
        "Compare Apple's 2022 and 2023 annual reports",
        companies=COMPANIES,
    )

    assert result.filters.filing_date_from == date(2022, 1, 1)
    assert result.filters.filing_date_to == date(2023, 12, 31)


def test_preprocess_preserves_caller_date_bounds() -> None:
    filters = SearchFilters(
        filing_date_from=date(2024, 2, 1),
        filing_date_to=date(2024, 3, 1),
    )
    result = preprocess_query(
        "What did Apple disclose in 2022?",
        companies=COMPANIES,
        filters=filters,
    )

    assert result.filters.filing_date_from == filters.filing_date_from
    assert result.filters.filing_date_to == filters.filing_date_to


def test_preprocess_does_not_treat_sec_form_suffix_as_ticker() -> None:
    # SEC form names must not leak their letter suffixes into ticker detection.
    companies = [
        *COMPANIES,
        CompanyReference(ticker="Q", name="Qnity Electronics, Inc."),
    ]
    result = preprocess_query(
        "Does acceleration in 10-K/10-Q Risk Factors language churn contain "
        "information about subsequent equity returns?",
        companies=companies,
    )

    assert result.filters.tickers == []
    assert result.filters.form_types == ["10-K", "10-Q"]
    assert result.filters.sections == ["Risk Factors"]


def test_preprocess_still_detects_explicit_single_letter_ticker() -> None:
    companies = [
        *COMPANIES,
        CompanyReference(ticker="Q", name="Qnity Electronics, Inc."),
    ]
    result = preprocess_query(
        "What changed in Q risk factors in its latest 10-Q?",
        companies=companies,
    )

    assert result.filters.tickers == ["Q"]
    assert result.filters.form_types == ["10-Q"]
    assert result.filters.sections == ["Risk Factors"]


def test_company_name_beats_an_overlapping_alias_but_keeps_other_issuers() -> None:
    companies = [
        CompanyReference(ticker="MS", name="Morgan Stanley"),
        CompanyReference(ticker="SWK", name="Stanley Black & Decker"),
        CompanyReference(ticker="A", name="Agilent Technologies"),
        CompanyReference(ticker="O", name="Realty Income"),
        CompanyReference(ticker="AOS", name="A. O. Smith Corp"),
    ]
    result = preprocess_query("Morgan Stanley and A. O. Smith sales", companies=companies)
    assert result.filters.tickers == ["AOS", "MS"]
    result = preprocess_query("Morgan Stanley and Stanley Black & Decker", companies=companies)
    assert result.filters.tickers == ["MS", "SWK"]
