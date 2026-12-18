from app.fetch_classifier import classify_fetch_result


def test_normal_html():
    result = classify_fetch_result(
        status_code=200,
        content_type="text/html",
        html="<html><body>" + ("正常正文 " * 100) + "</body></html>",
        text="正常正文 " * 100,
    )

    assert result["status"] == "ok"
    assert result["retryable_with_browser"] is False


def test_403_requires_browser():
    result = classify_fetch_result(
        status_code=403,
        content_type="text/html",
        html="<html><body>Forbidden</body></html>",
        text="Forbidden",
    )

    assert result["status"] == "access_restricted"
    assert result["retryable_with_browser"] is True
    assert result["recommended_tool"] == "browser_fetch"


def test_js_required():
    result = classify_fetch_result(
        status_code=200,
        content_type="text/html",
        html="""
        <html>
          <body>
            <div id="root"></div>
            <script src="/app.js"></script>
          </body>
        </html>
        """,
        text="",
    )

    assert result["status"] == "js_render_required"
    assert result["retryable_with_browser"] is True


def test_access_denied_page_with_200():
    result = classify_fetch_result(
        status_code=200,
        content_type="text/html",
        html="<html><body>Access Denied</body></html>",
        text="Access Denied",
    )

    assert result["status"] == "access_restricted"
    assert result["retryable_with_browser"] is True


def test_404_not_browser_retryable():
    result = classify_fetch_result(
        status_code=404,
        content_type="text/html",
        html="<html><body>Not Found</body></html>",
        text="Not Found",
    )

    assert result["status"] == "http_error"
    assert result["retryable_with_browser"] is False
