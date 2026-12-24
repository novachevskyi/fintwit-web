from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.runtime.enricher import CLASSIFICATION_TTL_SECONDS, AssetEnricher

STOCK_FINANCIALS = {
    "price": 185.0,
    "change_percent": 1.5,
    "volume": 80_000_000,
    "website": "https://finance.yahoo.com/quote/AAPL",
}

CRYPTO_FINANCIALS = {
    "price": 45_000.0,
    "change_percent": 3.2,
    "volume": 25_000_000_000.0,
    "website": "https://www.coingecko.com/en/coins/bitcoin",
}


def _route_price(entry):
    """Mimic ticker-price-data: crypto entries get crypto financials, else stock.

    Price routing now lives in ``ticker_price_data.price_from_classification``;
    these tests stub that seam and assert the enricher feeds it correctly
    classified entries (right ``kind``/``yahoo_lookup``).
    """
    kind = str(entry.get("kind") or entry.get("category") or "").upper()
    return CRYPTO_FINANCIALS if kind == "CRYPTO" else STOCK_FINANCIALS


@pytest.fixture(autouse=True)
def _enricher_defaults():
    with (
        patch(
            "app.runtime.enricher.get_tradingview_ta_summary",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.runtime.enricher.get_signa_signal",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.runtime.enricher.get_stocktwits_sentiment",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.runtime.enricher.price_from_classification",
            new=AsyncMock(side_effect=_route_price),
        ),
        patch(
            "app.runtime.enricher.get_fundamentals",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "app.runtime.enricher.get_price_history",
            new=AsyncMock(return_value=None),
        ),
    ):
        yield


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_classifier_result(
    symbol,
    kind,
    name="Test Asset",
    market_cap=1_000_000,
    meta=None,
    sector=None,
    industry=None,
    company_profile=None,
    fundamentals=None,
):
    """Return a mock object that looks like a TickerClassifier result row."""
    r = MagicMock()
    r.symbol = symbol
    r.kind = kind
    r.name = name
    r.market_cap = market_cap
    r.meta = meta or {}
    r.sector = sector
    r.industry = industry
    r.company_profile = company_profile
    r.fundamentals = fundamentals
    return r


TRADINGVIEW_TA = {
    "source": "tradingview_ta",
    "website": "https://www.tradingview.com/symbols/NASDAQ-AAPL/",
    "symbol": "AAPL",
    "exchange": "NASDAQ",
    "screener": "america",
    "four_h": {
        "interval": "four_h",
        "recommendation": "Buy",
        "buy": 10,
        "neutral": 8,
        "sell": 4,
        "summary": "Buy\n10📈 8⌛️ 4📉",
    },
    "one_d": {
        "interval": "one_d",
        "recommendation": "Strong Buy",
        "buy": 13,
        "neutral": 7,
        "sell": 2,
        "summary": "Strong Buy\n13📈 7⌛️ 2📉",
    },
}

SIGNA_SIGNAL = {
    "source": "signa",
    "symbol": "AAPL",
    "signal": "Bullish",
    "score": 74.0,
    "trend": "up",
    "confidence": 0.81,
    "timeframe": "1D",
    "website": "https://app.getsigna.ai/?sym=AAPL",
}

STOCKTWITS_SENTIMENT = {
    "source": "stocktwits",
    "symbol": "AAPL",
    "bullish_percent": 62.5,
    "bearish_percent": 37.5,
    "message_volume": 120,
    "as_of": "2026-09-02T08:00:00.000Z",
    "website": "https://stocktwits.com/symbol/AAPL",
}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_classify_empty_input_returns_empty_list():
    enricher = AssetEnricher()
    result = await enricher.classify([])
    assert result == []


@pytest.mark.asyncio
async def test_classify_whitespace_symbols_are_filtered():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY")
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL", ""])
    assert len(result) == 1


@pytest.mark.asyncio
async def test_classify_equity_fetches_stock_info():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", 3_000_000_000_000
    )
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])
    assert result[0]["symbol"] == "AAPL"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_crypto_fetches_crypto_info():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("BTC", "CRYPTO", "Bitcoin", 900_000_000_000)
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["BTC"])
    assert result[0]["financials"] == CRYPTO_FINANCIALS


@pytest.mark.asyncio
async def test_classify_equity_attaches_tradingview_ta_summary():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", 3_000_000_000_000
    )
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_tradingview_ta_summary",
            new=AsyncMock(return_value=TRADINGVIEW_TA),
        ),
    ):
        result = await enricher.classify(["AAPL"])

    assert result[0]["financials"]["technical_analysis"] == TRADINGVIEW_TA


@pytest.mark.asyncio
async def test_classify_equity_attaches_signa_signal():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", 3_000_000_000_000
    )
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_signa_signal",
            new=AsyncMock(return_value=SIGNA_SIGNAL),
        ) as mock_signa,
    ):
        result = await enricher.classify(["AAPL"])

    mock_signa.assert_awaited_once_with("AAPL")
    assert result[0]["financials"]["signa"] == SIGNA_SIGNAL


@pytest.mark.asyncio
async def test_classify_crypto_does_not_fetch_signa_signal():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("BTC", "CRYPTO", "Bitcoin")
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_signa_signal",
            new=AsyncMock(return_value=SIGNA_SIGNAL),
        ) as mock_signa,
    ):
        result = await enricher.classify(["BTC"])

    mock_signa.assert_not_awaited()
    assert "signa" not in result[0]["financials"]


@pytest.mark.asyncio
async def test_classify_equity_attaches_stocktwits_sentiment():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", 3_000_000_000_000
    )
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_stocktwits_sentiment",
            new=AsyncMock(return_value=STOCKTWITS_SENTIMENT),
        ) as mock_stocktwits,
    ):
        result = await enricher.classify(["AAPL"])

    mock_stocktwits.assert_awaited_once_with("AAPL")
    assert result[0]["financials"]["stocktwits_sentiment"] == STOCKTWITS_SENTIMENT


@pytest.mark.asyncio
async def test_classify_crypto_also_fetches_stocktwits_sentiment():
    """StockTwits covers crypto too, unlike the equity-only Signa signal."""
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("BTC", "CRYPTO", "Bitcoin")
    crypto_sentiment = {**STOCKTWITS_SENTIMENT, "symbol": "BTC"}
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_stocktwits_sentiment",
            new=AsyncMock(return_value=crypto_sentiment),
        ) as mock_stocktwits,
    ):
        result = await enricher.classify(["BTC"])

    mock_stocktwits.assert_awaited_once_with("BTC")
    assert result[0]["financials"]["stocktwits_sentiment"] == crypto_sentiment


@pytest.mark.asyncio
async def test_classify_equity_attaches_sparkline():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", 3_000_000_000_000
    )
    price_history = [
        {"t": "2026-01-07T14:30:00Z", "close": 184.0, "high": 184.5, "low": 183.5},
        {"t": "2026-01-07T14:35:00Z", "close": 185.0, "high": 185.5, "low": 184.0},
    ]
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_price_history",
            new=AsyncMock(return_value=price_history),
        ) as mock_history,
    ):
        result = await enricher.classify(["AAPL"])

    mock_history.assert_awaited_once_with("AAPL", range_="1d", interval="5m")
    assert result[0]["financials"]["sparkline"] == [184.0, 185.0]


@pytest.mark.asyncio
async def test_classify_crypto_sparkline_uses_usd_lookup():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("BTC", "CRYPTO", "Bitcoin")
    price_history = [
        {
            "t": "2026-01-07T14:30:00Z",
            "close": 94_000.0,
            "high": 94_500.0,
            "low": 93_500.0,
        },
    ]
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_price_history",
            new=AsyncMock(return_value=price_history),
        ) as mock_history,
    ):
        result = await enricher.classify(["BTC"])

    mock_history.assert_awaited_once_with("BTC-USD", range_="1d", interval="5m")
    assert result[0]["financials"]["sparkline"] == [94_000.0]


@pytest.mark.asyncio
async def test_classify_omits_sparkline_when_history_unavailable():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", 3_000_000_000_000
    )
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])

    assert "sparkline" not in result[0]["financials"]


@pytest.mark.asyncio
async def test_classify_etf_uses_yahoo_lookup_for_stock_info():
    enricher = AssetEnricher()
    classifier_row = {
        "ticker": "SPY",
        "category": "ETF",
        "name": "SPDR S&P 500 ETF",
        "yahoo_lookup": "SPY",
    }
    with patch.object(enricher._cls, "classify_async", return_value=[classifier_row]):
        result = await enricher.classify(["SPY"])

    assert result[0]["yahoo_lookup"] == "SPY"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_forex_uses_yahoo_lookup_for_stock_info():
    enricher = AssetEnricher()
    classifier_row = {
        "ticker": "EUR",
        "category": "forex",
        "name": "EUR Currency",
        "yahoo_lookup": "EURUSD=X",
    }
    with patch.object(enricher._cls, "classify_async", return_value=[classifier_row]):
        result = await enricher.classify(["EUR"])

    assert result[0]["yahoo_lookup"] == "EURUSD=X"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_dxy_uses_classifier_yahoo_lookup():
    enricher = AssetEnricher()
    classifier_row = {
        "ticker": "DXY",
        "category": "Index",
        "name": "US Dollar Index",
        "yahoo_lookup": "DX-Y.NYB",
    }
    with patch.object(enricher._cls, "classify_async", return_value=[classifier_row]):
        result = await enricher.classify(["DXY"])

    assert result[0]["yahoo_lookup"] == "DX-Y.NYB"
    assert result[0]["financials"] == STOCK_FINANCIALS
    assert str(result[0]["kind"]).upper() == "INDEX"


@pytest.mark.asyncio
async def test_classify_eurusd_pair_uses_local_forex_override():
    enricher = AssetEnricher()
    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify(["EURUSD"])

    mock_cls.assert_not_called()
    assert result[0]["symbol"] == "EURUSD"
    assert result[0]["kind"] == "FOREX"
    assert result[0]["name"] == "EUR/USD"
    assert result[0]["yahoo_lookup"] == "EURUSD=X"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("symbol", "canonical", "lookup", "kind"),
    [
        ("EUR/USD", "EURUSD", "EURUSD=X", "FOREX"),
        ("USDJPY=X", "USDJPY", "USDJPY=X", "FOREX"),
        ("USDCNH", "USDCNH", "USDCNH=X", "FOREX"),
        ("XAUUSD", "XAUUSD", "XAUUSD=X", "FOREX"),
        ("ES_F", "ES", "ES=F", "FUTURE"),
        ("NQ=F", "NQ", "NQ=F", "FUTURE"),
        ("CL_F", "CL=F", "CL=F", "FUTURE"),
        ("NG_F", "NG=F", "NG=F", "FUTURE"),
        ("GC_F", "GC=F", "GC=F", "FUTURE"),
        ("ZN_F", "ZN=F", "ZN=F", "FUTURE"),
        ("MNQ_F", "MNQ=F", "MNQ=F", "FUTURE"),
    ],
)
async def test_recognized_alias_uses_the_correct_price_instrument(
    symbol, canonical, lookup, kind
):
    enricher = AssetEnricher()
    with patch.object(enricher._cls, "classify_async", return_value=[]) as classifier:
        result = await enricher.classify([symbol])
    classifier.assert_not_called()
    assert result[0]["symbol"] == canonical
    assert result[0]["kind"] == kind
    assert result[0]["yahoo_lookup"] == lookup


@pytest.mark.asyncio
async def test_crude_futures_and_colgate_stock_keep_separate_prices():
    enricher = AssetEnricher()
    with patch.object(
        enricher._cls,
        "classify_async",
        return_value=[
            {
                "ticker": "CL",
                "category": "EQUITY",
                "name": "Colgate-Palmolive",
                "yahoo_lookup": "CL",
            }
        ],
    ) as classifier:
        result = await enricher.classify(["CL_F", "CL"])
    classifier.assert_awaited_once_with(["CL"])
    assert [(a["symbol"], a["kind"], a["yahoo_lookup"]) for a in result] == [
        ("CL=F", "FUTURE", "CL=F"),
        ("CL", "EQUITY", "CL"),
    ]


@pytest.mark.asyncio
async def test_classify_usoil_uses_local_commodity_override():
    enricher = AssetEnricher()
    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify(["USOIL"])

    mock_cls.assert_not_called()
    assert result[0]["symbol"] == "USOIL"
    assert result[0]["kind"] == "COMMODITY"
    assert result[0]["name"] == "Crude Oil"
    assert result[0]["yahoo_lookup"] == "CL=F"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_nq_uses_local_future_override():
    enricher = AssetEnricher()
    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify(["NQ"])

    mock_cls.assert_not_called()
    assert result[0]["symbol"] == "NQ"
    assert result[0]["kind"] == "FUTURE"
    assert result[0]["name"] == "E-mini Nasdaq-100 Futures"
    assert result[0]["yahoo_lookup"] == "NQ=F"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_ym_local_override_replaces_stale_cached_crypto():
    enricher = AssetEnricher()
    enricher._cache["YM"] = {
        "symbol": "YM",
        "kind": "CRYPTO",
        "name": "Wrong Cache Entry",
        "market_cap": None,
        "sector": None,
        "industry": None,
        "company_profile": None,
        "meta": None,
        "yahoo_lookup": "YM-USD",
    }

    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify(["YM"])

    mock_cls.assert_not_called()
    assert result[0]["kind"] == "FUTURE"
    assert result[0]["name"] == "E-mini Dow Futures"
    assert result[0]["yahoo_lookup"] == "YM=F"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_eth_uses_local_crypto_override():
    enricher = AssetEnricher()
    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify(["ETH"])

    mock_cls.assert_not_called()
    assert result[0]["symbol"] == "ETH"
    assert result[0]["kind"] == "CRYPTO"
    assert result[0]["name"] == "Ethereum"
    assert result[0]["financials"] == CRYPTO_FINANCIALS


@pytest.mark.asyncio
async def test_classify_eth_local_override_replaces_stale_cached_etf():
    enricher = AssetEnricher()
    enricher._cache["ETH"] = {
        "symbol": "ETH",
        "kind": "ETF",
        "name": "VanEck Ethereum ETF",
        "market_cap": None,
        "sector": None,
        "industry": None,
        "company_profile": None,
        "meta": None,
        "yahoo_lookup": "ETH",
    }

    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify(["ETH"])

    mock_cls.assert_not_called()
    assert result[0]["kind"] == "CRYPTO"
    assert result[0]["name"] == "Ethereum"
    assert result[0]["financials"] == CRYPTO_FINANCIALS


@pytest.mark.asyncio
async def test_classify_lowercase_crypto_kind_also_fetches_crypto_info():
    """Enricher handles both "CRYPTO" and "crypto" as the same kind."""
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("ETH", "crypto", "Ethereum")
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["ETH"])
    assert result[0]["financials"] == CRYPTO_FINANCIALS


@pytest.mark.asyncio
async def test_classify_unknown_kind_is_excluded_from_assets():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("XYZ", "UNKNOWN")
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["XYZ"])
    assert result == []


@pytest.mark.asyncio
async def test_classify_excludes_unknown_but_keeps_supported_kinds():
    enricher = AssetEnricher()
    unknown = _mock_classifier_result("OOTT", "UNKNOWN")
    equity = _mock_classifier_result("AAPL", "EQUITY")

    with patch.object(enricher._cls, "classify_async", return_value=[unknown, equity]):
        result = await enricher.classify(["OOTT", "AAPL"])

    assert len(result) == 1
    assert result[0]["symbol"] == "AAPL"
    assert result[0]["financials"] == STOCK_FINANCIALS


@pytest.mark.asyncio
async def test_classify_stock_service_returns_none():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY")
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.price_from_classification",
            new=AsyncMock(return_value=None),
        ),
    ):
        result = await enricher.classify(["AAPL"])
    assert result[0]["financials"] is None


@pytest.mark.asyncio
async def test_classify_crypto_service_returns_none():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("BTC", "CRYPTO")
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.price_from_classification",
            new=AsyncMock(return_value=None),
        ),
    ):
        result = await enricher.classify(["BTC"])
    assert result[0]["financials"] is None


@pytest.mark.asyncio
async def test_classify_normalizes_symbols_to_uppercase():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY")
    with patch.object(
        enricher._cls, "classify_async", return_value=[mock_result]
    ) as mock_cls:
        result = await enricher.classify(["aapl"])
    # Classifier should have been called with uppercase symbol
    mock_cls.assert_called_once_with(["AAPL"])
    assert result[0]["symbol"] == "AAPL"


@pytest.mark.asyncio
async def test_classify_uses_cache_on_second_call():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY")
    with patch.object(
        enricher._cls, "classify_async", return_value=[mock_result]
    ) as mock_cls:
        await enricher.classify(["AAPL"])
        await enricher.classify(["AAPL"])
    # classify_async must only be called once; second call uses cache
    mock_cls.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", ["BTC", "NEAR", "SOL"])
async def test_classify_ticker_shared_with_etf_is_pinned_to_crypto(symbol):
    # BTC/NEAR are also Yahoo ETFs (~$36 / ~$50); they must never be priced as one.
    enricher = AssetEnricher()
    enricher._cache[symbol] = {
        "symbol": symbol,
        "kind": "ETF",
        "name": "Some ETF",
        "market_cap": None,
        "sector": None,
        "industry": None,
        "company_profile": None,
        "meta": None,
        "yahoo_lookup": symbol,
    }

    with patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls:
        result = await enricher.classify([symbol])

    mock_cls.assert_not_called()
    assert result[0]["kind"] == "CRYPTO"
    assert result[0]["yahoo_lookup"] is None


@pytest.mark.asyncio
async def test_classification_cache_entries_expire():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY")
    with (
        patch.object(
            enricher._cls, "classify_async", return_value=[mock_result]
        ) as mock_cls,
        patch("app.runtime.enricher.time.monotonic") as clock,
    ):
        clock.return_value = 1_000.0
        await enricher.classify(["AAPL"])
        clock.return_value = 1_000.0 + CLASSIFICATION_TTL_SECONDS + 1
        await enricher.classify(["AAPL"])
    # A wrong classification must not stick for the life of the process.
    assert mock_cls.call_count == 2


@pytest.mark.asyncio
async def test_classify_deduplicates_symbols():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY")
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL", "AAPL", "aapl"])
    assert len(result) == 1


@pytest.mark.asyncio
async def test_classify_preserves_static_fields():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL",
        "EQUITY",
        "Apple Inc.",
        3_000_000_000_000,
        {"exchange": "NASDAQ"},
        sector="Information Technology",
        industry="Electronic Equipment, Instruments & Components",
        company_profile={
            "industry_group": "Technology Hardware & Equipment",
            "country": "United States",
            "exchange": "NASDAQ Global Select",
            "currency": "USD",
            "website": "http://www.apple.com",
            "market_cap_category": "Mega Cap",
        },
    )
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])
    assert result[0]["name"] == "Apple Inc."
    assert result[0]["market_cap"] == 3_000_000_000_000
    assert result[0]["sector"] == "Information Technology"
    assert result[0]["industry"] == "Electronic Equipment, Instruments & Components"
    assert result[0]["company_profile"] == {
        "industry_group": "Technology Hardware & Equipment",
        "country": "United States",
        "exchange": "NASDAQ Global Select",
        "currency": "USD",
        "website": "http://www.apple.com",
        "market_cap_category": "Mega Cap",
    }
    assert result[0]["meta"] == {"exchange": "NASDAQ"}


@pytest.mark.asyncio
async def test_classify_preserves_classifier_fundamentals_as_fallback():
    """ticker-classifier>=0.1.5 reads a snapshot off its own Yahoo quote.

    It's carried onto the entry but not used unless the fresh fetch (mocked
    to None by the autouse fixture here) comes up empty.
    """
    enricher = AssetEnricher()
    snapshot = {
        "market_cap": 3_000_000_000_000,
        "forward_pe": 30.7,
        "trailing_pe": 41.1,
        "avg_volume": 54_321_000,
        "currency": "USD",
    }
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", fundamentals=snapshot
    )
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])
    assert result[0]["fundamentals"] == snapshot


@pytest.mark.asyncio
async def test_classify_fundamentals_ignores_non_dict_classifier_payload():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", fundamentals="not-a-dict"
    )
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])
    assert result[0]["fundamentals"] is None


@pytest.mark.asyncio
async def test_classify_attaches_fundamentals_for_equity():
    """The fresh, hourly-cached Yahoo fetch is the primary source."""
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY", "Apple Inc.")
    fundamentals_payload = {
        "market_cap": 3_000_000_000_000,
        "forward_pe": 30.7,
        "trailing_pe": 41.1,
        "avg_volume": 54_321_000,
        "currency": "USD",
    }
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_fundamentals",
            new=AsyncMock(return_value=fundamentals_payload),
        ) as mock_get_fundamentals,
    ):
        result = await enricher.classify(["AAPL"])
    mock_get_fundamentals.assert_called_once_with("AAPL")
    assert result[0]["fundamentals"] == fundamentals_payload


@pytest.mark.asyncio
async def test_classify_prefers_fresh_fundamentals_over_classifier_snapshot():
    """A stale classifier snapshot never overrides a successful fresh fetch."""
    enricher = AssetEnricher()
    stale_snapshot = {"forward_pe": 999.0}
    fresh_payload = {"forward_pe": 30.7, "trailing_pe": 41.1}
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", fundamentals=stale_snapshot
    )
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_fundamentals",
            new=AsyncMock(return_value=fresh_payload),
        ),
    ):
        result = await enricher.classify(["AAPL"])
    assert result[0]["fundamentals"] == fresh_payload


@pytest.mark.asyncio
async def test_classify_falls_back_to_classifier_snapshot_when_fetch_fails():
    """A yfinance outage still leaves the classifier's own quote to show."""
    enricher = AssetEnricher()
    snapshot = {"forward_pe": 30.7, "trailing_pe": 41.1}
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", fundamentals=snapshot
    )
    with (
        patch.object(enricher._cls, "classify_async", return_value=[mock_result]),
        patch(
            "app.runtime.enricher.get_fundamentals",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ),
    ):
        result = await enricher.classify(["AAPL"])
    assert result[0]["fundamentals"] == snapshot


@pytest.mark.asyncio
async def test_classify_falls_back_to_classifier_snapshot_when_fetch_returns_none():
    enricher = AssetEnricher()
    snapshot = {"forward_pe": 30.7}
    mock_result = _mock_classifier_result(
        "AAPL", "EQUITY", "Apple Inc.", fundamentals=snapshot
    )
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])
    assert result[0]["fundamentals"] == snapshot


@pytest.mark.asyncio
async def test_classify_fundamentals_absent_when_both_sources_are_empty():
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY", "Apple Inc.")
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result = await enricher.classify(["AAPL"])
    assert result[0]["fundamentals"] is None


@pytest.mark.asyncio
async def test_classify_skips_fundamentals_fetch_for_non_equity_kinds():
    """Futures/commodities/indices/forex have no P/E or NAV to fetch."""
    enricher = AssetEnricher()
    with (
        patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls,
        patch(
            "app.runtime.enricher.get_fundamentals",
            new=AsyncMock(return_value={"market_cap": 1}),
        ) as mock_get_fundamentals,
    ):
        result = await enricher.classify(["NQ"])
    mock_cls.assert_not_called()
    mock_get_fundamentals.assert_not_called()
    assert result[0]["fundamentals"] is None


@pytest.mark.asyncio
async def test_classify_fetches_fundamentals_for_local_override_etf():
    """Local shortcuts (e.g. SPY) bypass the classifier but are still fund-like."""
    enricher = AssetEnricher()
    with (
        patch.object(enricher._cls, "classify_async", return_value=[]) as mock_cls,
        patch(
            "app.runtime.enricher.get_fundamentals",
            new=AsyncMock(return_value={"nav": 101.23}),
        ) as mock_get_fundamentals,
    ):
        result = await enricher.classify(["SPY"])
    mock_cls.assert_not_called()
    mock_get_fundamentals.assert_called_once_with("SPY")
    assert result[0]["fundamentals"] == {"nav": 101.23}


@pytest.mark.asyncio
async def test_classify_multiple_mixed_symbols():
    enricher = AssetEnricher()
    mock_aapl = _mock_classifier_result("AAPL", "EQUITY", "Apple Inc.")
    mock_btc = _mock_classifier_result("BTC", "CRYPTO", "Bitcoin")
    with patch.object(
        enricher._cls, "classify_async", return_value=[mock_aapl, mock_btc]
    ):
        result = await enricher.classify(["AAPL", "BTC"])
    assert len(result) == 2
    symbols = {r["symbol"] for r in result}
    assert symbols == {"AAPL", "BTC"}
    by_symbol = {r["symbol"]: r for r in result}
    assert by_symbol["AAPL"]["financials"] == STOCK_FINANCIALS
    assert by_symbol["BTC"]["financials"] == CRYPTO_FINANCIALS


@pytest.mark.asyncio
async def test_classify_does_not_mutate_cache_between_calls():
    """Each call should return a fresh copy, not a shared mutable dict."""
    enricher = AssetEnricher()
    mock_result = _mock_classifier_result("AAPL", "EQUITY", "Apple Inc.")
    with patch.object(enricher._cls, "classify_async", return_value=[mock_result]):
        result1 = await enricher.classify(["AAPL"])
        result2 = await enricher.classify(["AAPL"])
    # Mutating the first result should not affect the second
    result1[0]["name"] = "MUTATED"
    assert result2[0]["name"] == "Apple Inc."
