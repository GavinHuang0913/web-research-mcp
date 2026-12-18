from app.pdf_fetcher import is_pdf_response, classify_pdf_result

def test_pdf_content_type():
    assert is_pdf_response(
        content_type="application/pdf",
        content=b"not-important",
    )


def test_pdf_magic_header():
    assert is_pdf_response(
        content_type="application/octet-stream",
        content=b"%PDF-1.7",
    )


def test_html_not_pdf():
    assert not is_pdf_response(
        content_type="text/html",
        content=b"<html></html>",
    )

def test_classify_good_pdf_result():
    parsed = {
        "status": "ok",
        "quality_score": 0.90,
        "text": (
            "Yue Yuen Industrial Holdings "
            "MONTHLY REVENUE ANNOUNCEMENT "
            "FOR MAY 2026"
        ),
    }

    result = classify_pdf_result(
        url=(
            "https://investor.yueyuen.com/"
            "monthly-revenue-may-2026.pdf"
        ),
        parsed=parsed,
    )

    assert result is not None
    assert (
        result["document_type"]
        == "monthly_revenue"
    )
    assert result["company_id"] == "yue_yuen"
    assert result["period"] == "2026-05"


def test_do_not_classify_low_quality_pdf():
    parsed = {
        "status": "low_quality_text",
        "quality_score": 0.20,
        "text": "FF301 ⊈ಊṉọ",
    }

    result = classify_pdf_result(
        url="https://example.com/test.pdf",
        parsed=parsed,
    )

    assert result is None
