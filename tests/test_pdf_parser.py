from app.pdf_parser import (
    ParserAttempt,
    analyze_text_structure,
    calculate_text_quality,
    choose_best_attempt,
)


def make_attempt(
    parser: str,
    quality_score: float,
    text_length: int,
) -> ParserAttempt:
    return ParserAttempt(
        parser=parser,
        status="ok",
        quality_score=quality_score,
        quality_metrics={
            "quality_score": quality_score,
        },
        text_length=text_length,
        total_pages=1,
        processed_pages=1,
        pages=[],
        text="x" * text_length,
    )


def test_normal_chinese_quality():
    result = calculate_text_quality(
        """
        裕元工業股份有限公司公告
        2026年5月營業收入為新台幣
        12,345,678仟元，較去年同期增加10.5%。
        累計營業收入為58,765,432仟元。
        """
    )

    assert result["quality_score"] >= 0.55
    assert (
        result["suspicious_script_ratio"]
        < 0.05
    )


def test_normal_english_quality():
    result = calculate_text_quality(
        """
        NIKE, Inc. reported fiscal 2026 revenue
        of $46.3 billion. Inventories decreased
        5 percent compared with the prior year.
        """
    )

    assert result["quality_score"] >= 0.50


def test_garbled_text_quality():
    result = calculate_text_quality(
        """
        FF301
        ∉ 
        ⊈ಊṉọᄅḸі
        ٳٺܢܢ⦁ ҂ℳႨ෮ഈ൧
        䩏⊺ỡğ ),%
        """
    )

    assert result["quality_score"] < 0.45
    assert (
        result["suspicious_script_ratio"]
        > 0.05
        or result["script_diversity"] > 0.0
    )


def test_mixed_financial_table_quality():
    result = calculate_text_quality(
        """
        公司名稱 月營收 去年同期 YoY
        豐泰 8,123,456 7,654,321 6.13%
        鈺齊-KY 1,234,567 1,100,000 12.23%
        """
    )

    assert result["quality_score"] >= 0.50


def test_text_structure_detects_script_mixture():
    result = analyze_text_structure(
        "裕元工業 FF301 ṉọ Kannada ಊ Arabic ٳٺ"
    )

    assert result["script_diversity"] > 0
    assert (
        result["suspicious_script_ratio"]
        > 0
    )


def test_choose_best_quality():
    attempts = [
        make_attempt(
            "pymupdf",
            0.40,
            1000,
        ),
        make_attempt(
            "pdfplumber",
            0.80,
            800,
        ),
        make_attempt(
            "pypdf",
            0.60,
            1200,
        ),
    ]

    best = choose_best_attempt(attempts)

    assert best.parser == "pdfplumber"


def test_same_quality_prefers_more_text():
    attempts = [
        make_attempt(
            "pymupdf",
            0.80,
            500,
        ),
        make_attempt(
            "pdfplumber",
            0.80,
            1000,
        ),
    ]

    best = choose_best_attempt(attempts)

    assert best.parser == "pdfplumber"
