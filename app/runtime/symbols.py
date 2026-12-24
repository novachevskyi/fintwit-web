import re
from typing import Iterable

_HASHTAG_RE = re.compile(r"(?<!\w)#([A-Za-z][A-Za-z0-9_]{0,29})\b")
# Share the supported pair universe with the asset classifier. Bare currency
# codes and ordinary words remain excluded from text recognition.
FOREX_CODES = frozenset(
    "USD EUR JPY GBP AUD CAD CHF NZD CNY CNH HKD SGD SEK NOK DKK TRY RUB "
    "PLN CZK HUF ZAR MXN BRL INR KRW XAU XAG".split()
)
FUTURE_NAMES = {
    "ES": "E-mini S&P 500 Futures",
    "NQ": "E-mini Nasdaq-100 Futures",
    "YM": "E-mini Dow Futures",
    "RTY": "E-mini Russell 2000 Futures",
    "MES": "Micro E-mini S&P 500 Futures",
    "MNQ": "Micro E-mini Nasdaq-100 Futures",
    "MYM": "Micro E-mini Dow Futures",
    "M2K": "Micro E-mini Russell 2000 Futures",
    "CL": "WTI Crude Oil Futures",
    "BZ": "Brent Crude Oil Futures",
    "NG": "Natural Gas Futures",
    "GC": "Gold Futures",
    "SI": "Silver Futures",
    "HG": "Copper Futures",
    "ZN": "10-Year Treasury Note Futures",
    "ZB": "Treasury Bond Futures",
    "ZF": "5-Year Treasury Note Futures",
    "ZT": "2-Year Treasury Note Futures",
}
_CURRENCY_CODES = "|".join(sorted(FOREX_CODES))
_FUTURE_ROOTS = "|".join(sorted(FUTURE_NAMES, key=lambda root: (-len(root), root)))
_FOREX_PATTERN = (
    rf"(?P<base>{_CURRENCY_CODES})(?:\s*/\s*|-?)"
    rf"(?P<quote>{_CURRENCY_CODES})(?:=X)?"
)
_FUTURE_PATTERN = rf"(?P<future>{_FUTURE_ROOTS})(?:_F|=F)"
_FOREX_RE = re.compile(_FOREX_PATTERN, re.IGNORECASE)
_FUTURE_RE = re.compile(_FUTURE_PATTERN, re.IGNORECASE)
_SYMBOL_RE = re.compile(
    rf"(?<![\w@])(?:[$#]?{_FOREX_PATTERN}|[$#]?{_FUTURE_PATTERN}"
    r"|\$(?P<ticker>[A-Za-z][A-Za-z0-9]{0,9}))(?![\w=])",
    re.IGNORECASE,
)
_LINK_OR_HANDLE_RE = re.compile(
    r"https?://\S+|www\.\S+|(?<!\w)@[A-Za-z0-9_]+", re.IGNORECASE
)


def normalize_symbol(value: str) -> str:
    """Canonicalize explicit pair/futures aliases without guessing stock names."""
    symbol = value.strip().lstrip("#$").upper()
    pair = _FOREX_RE.fullmatch(symbol)
    if pair and pair["base"] != pair["quote"]:
        return pair["base"] + pair["quote"]
    future = _FUTURE_RE.fullmatch(symbol)
    if future:
        root = future["future"]
        # These roots already identify futures in saved data and API filters.
        # Other roots retain =F so CL (Colgate), NG, SI, etc. stay distinct.
        return root if root in {"ES", "NQ", "YM"} else f"{root}=F"
    return symbol


def _normalize(values: Iterable[str] | None, *, upper: bool) -> list[str]:
    if not values:
        return []

    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not value:
            continue
        token = value.strip().lstrip("#$")
        if not token:
            continue
        token = token.upper() if upper else token
        if token not in seen:
            seen.add(token)
            out.append(token)
    return out


def extract_symbols_from_text(text: str | None) -> tuple[list[str], list[str]]:
    if not text:
        return [], []

    searchable = _LINK_OR_HANDLE_RE.sub(" ", text)
    symbols = []
    for match in _SYMBOL_RE.finditer(searchable):
        if match["base"] and match["base"].upper() == match["quote"].upper():
            continue
        symbols.append(normalize_symbol(match[0]))
    tickers = _normalize(symbols, upper=True)
    hashtags = _normalize(_HASHTAG_RE.findall(searchable), upper=True)
    return tickers, hashtags


def merge_symbols(
    text: str | None,
    tickers: Iterable[str] | None,
    hashtags: Iterable[str] | None,
) -> tuple[list[str], list[str]]:
    base_tickers = _normalize(
        [normalize_symbol(value) for value in (tickers or []) if value], upper=True
    )
    base_hashtags = _normalize(hashtags, upper=True)
    text_tickers, text_hashtags = extract_symbols_from_text(text)

    if text and base_tickers:
        # X may report the EUR part of "$EUR/USD" or CL in "$CL=F" as a
        # cashtag entity. Prefer the complete instrument, unless the same
        # post separately mentions "$EUR" or "$CL" too.
        matches = list(_SYMBOL_RE.finditer(_LINK_OR_HANDLE_RE.sub(" ", text)))
        standalone = {m["ticker"].upper() for m in matches if m["ticker"]}
        partial = {
            (m["base"] or m["future"]).upper()
            for m in matches
            if not m["ticker"] and m[0].startswith("$")
        }
        base_tickers = [s for s in base_tickers if s not in partial - standalone]

    merged_tickers = _normalize([*base_tickers, *text_tickers], upper=True)
    merged_hashtags = _normalize([*base_hashtags, *text_hashtags], upper=True)
    return merged_tickers, merged_hashtags


# X writes some crypto cashtags as "smart" tags: the post shows "$BTC" but the
# text the API returns says "bitcoin:native" (issue #216). The slug is the
# chain's coin id; these are the ones whose symbol differs from the slug.
_NATIVE_COIN_SYMBOLS = {
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "solana": "SOL",
    "ripple": "XRP",
    "xrp": "XRP",
    "dogecoin": "DOGE",
    "cardano": "ADA",
    "binancecoin": "BNB",
    "bnb": "BNB",
    "tron": "TRX",
    "avalanche": "AVAX",
    "polkadot": "DOT",
    "litecoin": "LTC",
    "polygon": "POL",
    "near": "NEAR",
    "sui": "SUI",
    "aptos": "APT",
    "toncoin": "TON",
    "ton": "TON",
    "stellar": "XLM",
    "cosmos": "ATOM",
    "hyperliquid": "HYPE",
    "monero": "XMR",
}

_SMART_CASHTAG_RE = re.compile(
    r"(?<![\w$])\$?([a-z0-9]+(?:-[a-z0-9]+)*):native\b", re.IGNORECASE
)


def normalize_smart_cashtags(
    text: str | None, tickers: Iterable[str] | None = None
) -> str | None:
    """Rewrite X's ``bitcoin:native`` smart cashtags to ``$BTC``.

    A slug missing from the table above takes the tweet's one ticker that the
    text doesn't already spell out as a cashtag, if there is exactly one, and
    otherwise its own uppercased name.
    """
    if not text or ":native" not in text.lower():
        return text

    written = set(extract_symbols_from_text(text)[0])
    unmatched = [t for t in _normalize(tickers, upper=True) if t not in written]

    def replace(match: re.Match[str]) -> str:
        slug = match.group(1).lower()
        symbol = _NATIVE_COIN_SYMBOLS.get(slug)
        if symbol is None:
            symbol = unmatched[0] if len(unmatched) == 1 else slug.upper()
        return f"${symbol}"

    return _SMART_CASHTAG_RE.sub(replace, text)
