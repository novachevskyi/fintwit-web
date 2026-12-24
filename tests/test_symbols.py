import pytest

from app.runtime.symbols import extract_symbols_from_text, merge_symbols


def test_extract_symbols_from_text_parses_tickers_and_hashtags():
    tickers, hashtags = extract_symbols_from_text(
        "Bullish on $aapl and #btc while watching #macro"
    )
    assert tickers == ["AAPL"]
    assert hashtags == ["BTC", "MACRO"]


def test_merge_symbols_combines_existing_with_text_symbols_without_duplicates():
    tickers, hashtags = merge_symbols(
        "Setup on $SPY and #btc",
        ["AAPL", "$SPY"],
        ["macro", "#BTC"],
    )
    assert tickers == ["AAPL", "SPY"]
    assert hashtags == ["MACRO", "BTC"]


def test_merge_symbols_handles_empty_text_and_none_arrays():
    tickers, hashtags = merge_symbols(None, None, None)
    assert tickers == []
    assert hashtags == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("EUR/USD breaks higher; USDJPY drops", ["EURUSD", "USDJPY"]),
        ("eurusd, eur / gbp and #AUDJPY", ["EURUSD", "EURGBP", "AUDJPY"]),
        ("$EUR/USD $EURUSD EURUSD=X EUR-USD", ["EURUSD"]),
        (
            "USD/CNH, USDMXN, XAU/USD and XAGUSD",
            ["USDCNH", "USDMXN", "XAUUSD", "XAGUSD"],
        ),
        ("$ES_F #NQ_F YM_F ES=F $NQ=F", ["ES", "NQ", "YM"]),
        ("$CL_F $CL=F $CL $NG_F $NG", ["CL=F", "CL", "NG=F", "NG"]),
        ("$GC_F #SI_F HG=F #ZN_F $ZB_F", ["GC=F", "SI=F", "HG=F", "ZN=F", "ZB=F"]),
        ("$MES_F $MNQ_F $M2K_F", ["MES=F", "MNQ=F", "M2K=F"]),
        ("#macro #stocks ES NQ CL NG USD EUR TRY ALL are words", []),
        ("USDUSD EUR/EUR ABCUSD #FAKE_F", []),
        ("https://example.com/EURUSD?q=$SPY @EURUSD @NQ_F EURUSDTrader", []),
    ],
)
def test_recognize_pairs_and_explicit_futures_without_word_false_positives(
    text, expected
):
    assert extract_symbols_from_text(text)[0] == expected


def test_normalize_metadata_aliases_and_keep_hashtags():
    tickers, hashtags = merge_symbols(
        "EUR/USD and #ES_F #CL_F",
        ["EUR/USD", "EURUSD=X", "ES=F", "CL_F"],
        ["#ES_F"],
    )
    assert tickers == ["EURUSD", "ES", "CL=F"]
    assert hashtags == ["ES_F", "CL_F"]


def test_full_pair_and_future_replace_partial_x_entities():
    tickers, _ = merge_symbols("$EUR/USD and $CL=F", ["EUR", "CL"], [])
    assert tickers == ["EURUSD", "CL=F"]


def test_separate_stock_cashtag_survives_future_entity_repair():
    tickers, _ = merge_symbols("$CL_F vs $CL; $EUR/USD and $EUR", ["CL", "EUR"], [])
    assert tickers == ["CL", "EUR", "CL=F", "EURUSD"]
