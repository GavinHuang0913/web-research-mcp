from app.document_classifier import (
    classify_document,
)


def test_quarter_before_year():
    result = classify_document(
        title=(
            "adidas AG Q1 2026 "
            "Earnings Call Transcript"
        ),
        text=(
            "adidas earnings conference "
            "call transcript"
        ),
    )

    assert result["period"] == "2026Q1"


def test_fiscal_quarter_before_year():
    result = classify_document(
        title=(
            "NIKE Q4 FY2026 "
            "Earnings Call Transcript"
        ),
        text=(
            "NIKE fiscal earnings call"
        ),
    )

    assert result["period"] == "FY2026Q4"


def test_quarter_with_dash():
    result = classify_document(
        title="adidas Q2-2026 results",
        text="quarterly results",
    )

    assert result["period"] == "2026Q2"


def test_yue_yuen_monthly_revenue():
    result = classify_document(
        url=(
            "https://investor.yueyuen.com/"
            "20260610171601807412197718_en.pdf"
        ),
        title=(
            "MONTHLY REVENUE ANNOUNCEMENT "
            "FOR MAY 2026"
        ),
        text=(
            "Yue Yuen Industrial Holdings "
            "Limited announces its net "
            "consolidated operating revenue "
            "for May 2026."
        ),
    )

    assert (
        result["document_type"]
        == "monthly_revenue"
    )

    assert result["company_id"] == "yue_yuen"
    assert result["period"] == "2026-05"
    assert result["is_official"] is True
    assert (
        result["official_source_type"]
        == "official_ir"
    )

    assert result["confidence"] >= 0.8


def test_yue_yuen_stock_change_notice():
    result = classify_document(
        url=(
            "https://investor.yueyuen.com/"
            "20260601173202274812181158_tc.pdf"
        ),
        title=(
            "已發行股份及庫存股份變動"
        ),
        text=(
            "裕元工業股份有限公司"
            "已發行股份及庫存股份變動"
        ),
    )

    assert (
        result["document_type"]
        == "stock_change_notice"
    )

    assert result["company_id"] == "yue_yuen"
    assert result["is_official"] is True


def test_nike_earnings_release():
    result = classify_document(
        url=(
            "https://investors.nike.com/"
            "financial-results.html"
        ),
        title=(
            "NIKE Reports Fiscal 2026 "
            "Fourth Quarter Results"
        ),
        text=(
            "NIKE, Inc. reported fiscal "
            "2026 fourth quarter and "
            "full year results."
        ),
        period_hint="FY2026Q4",
    )

    assert (
        result["document_type"]
        == "earnings_release"
    )

    assert result["company_id"] == "nike"
    assert result["period"] == "FY2026Q4"
    assert result["is_official"] is True


def test_earnings_call_transcript():
    result = classify_document(
        url=(
            "https://example.com/"
            "adidas-q1-2026-transcript"
        ),
        title=(
            "adidas AG Q1 2026 "
            "Earnings Call Transcript"
        ),
        text=(
            "adidas earnings conference "
            "call transcript"
        ),
    )

    assert (
        result["document_type"]
        == "earnings_call_transcript"
    )

    assert result["company_id"] == "adidas"
    assert result["period"] == "2026Q1"
    assert result["is_official"] is False


def test_unknown_document():
    result = classify_document(
        title="Random document",
        text="No financial information.",
    )

    assert (
        result["status"]
        == "unknown_document_type"
    )

    assert result["document_type"] == "unknown"
