from datetime import date, datetime

from app.bot_exchange_rate import (
    build_csv_url,
    normalize_currency,
    normalize_date,
    parse_bot_csv,
    parse_bot_datetime,
)


def test_normalize_date():
    assert (
        normalize_date("2026/06/30")
        == date(2026, 6, 30)
    )

    assert (
        normalize_date("20260630")
        == date(2026, 6, 30)
    )


def test_normalize_currency():
    assert normalize_currency("usd") == "USD"
    assert normalize_currency(" cny ") == "CNY"


def test_build_csv_url():
    result = build_csv_url(
        quote_date=date(2026, 6, 30),
        currency="USD",
    )

    assert result.endswith(
        "/2026-06-30/USD"
    )


def test_parse_bot_csv():
    content = (
        "幣別,匯率,現金,即期,"
        "匯率,現金,即期\n"
        "USD,本行買入,30.10000,"
        "30.50000,本行賣出,"
        "30.90000,30.70000\n"
    ).encode("utf-8-sig")

    result = parse_bot_csv(
        content=content,
        currency="USD",
    )

    assert result == {
        "cash_buying": 30.1,
        "cash_selling": 30.9,
        "spot_buying": 30.5,
        "spot_selling": 30.7,
    }

def test_parse_bot_datetime():
    result = parse_bot_datetime(
        "2025/06/30 09:01:41"
    )

    assert result == datetime(
        2025,
        6,
        30,
        9,
        1,
        41,
    )


def test_parse_bot_datetime_invalid():
    assert (
        parse_bot_datetime(
            "not-a-date"
        )
        is None
    )
