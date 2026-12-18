from app.financial_document_discovery import (
    extract_financial_documents,
)


def test_extract_adidas_q1_documents():
    html = """
    <html>
      <body>
        <section>
          <h2>2026</h2>
          <h3>Q1</h3>

          <div>
            <span>Quarterly Results Release</span>
            <a href="
              https://res.cloudinary.com/example/
              adidasAG_Q1_2026_Results_EN_Final.pdf
            ">
              PDF
            </a>
          </div>

          <div>
            <span>Financial Supplement</span>
            <a href="
              https://res.cloudinary.com/example/
              adidasAG_Q1_2026_Financial_Supplement_EN.pdf
            ">
              PDF
            </a>
          </div>
        </section>
      </body>
    </html>
    """

    results = extract_financial_documents(
        html=html,
        base_url=(
            "https://www.adidas-group.com/"
            "en/investors/financial-reports"
        ),
        year=2026,
        period="Q1",
    )

    types = {
        item["document_type"]
        for item in results
    }

    assert (
        "quarterly_results_release"
        in types
    )

    assert (
        "financial_supplement"
        in types
    )


def test_ignore_wrong_period():
    html = """
    <a href="
      https://res.cloudinary.com/example/
      adidasAG_Q2_2026_Results_EN.pdf
    ">
      Quarterly Results Release
    </a>
    """

    results = extract_financial_documents(
        html=html,
        base_url=(
            "https://www.adidas-group.com/"
            "en/investors/financial-reports"
        ),
        year=2026,
        period="Q1",
    )

    assert results == []


def test_extract_embedded_pdf_url():
    html = """
    <script>
    {
      "download":
      "https:\\/\\/res.cloudinary.com\\/example\\/
      adidasAG_Q1_2026_Financial_Supplement_EN.pdf"
    }
    </script>
    """

    results = extract_financial_documents(
        html=html,
        base_url=(
            "https://www.adidas-group.com/"
            "en/investors/financial-reports"
        ),
        year=2026,
        period="Q1",
    )

    assert len(results) == 1

    assert (
        results[0]["document_type"]
        == "financial_supplement"
    )


def test_remove_duplicate_urls():
    html = """
    <a href="
      https://res.cloudinary.com/example/
      adidasAG_Q1_2026_Results_EN.pdf
    ">
      Quarterly Results Release
    </a>

    <script>
    {
      "url":
      "https://res.cloudinary.com/example/
      adidasAG_Q1_2026_Results_EN.pdf"
    }
    </script>
    """

    results = extract_financial_documents(
        html=html,
        base_url=(
            "https://www.adidas-group.com/"
            "en/investors/financial-reports"
        ),
        year=2026,
        period="Q1",
    )

    assert len(results) == 1
