# app/api/main.py (updated bits)
import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import async_sessionmaker
from ticker_price_data import close_shared_pool, get_stock_info

from ..infra.db import create_engine, init_db
from ..infra.repos import (
    AdvisorRepo,
    BreakoutRepo,
    CusipTickerRepo,
    GammaExposureRepo,
    MarketBreadthRepo,
    IbkrRepo,
    PortfolioRepo,
    RedditTrendRepo,
    TraderCallRepo,
    TweetRepo,
)
from .auth import api_key_dep
from ..ml.options_ner import OptionsRecognizer, options_ner_enabled
from ..ml.sentiment import FinTwitSentiment
from ..runtime.advisor_evaluator import (
    DEFAULT_INTERVAL as ADVISOR_EVAL_INTERVAL,
    run_advisor_evaluation,
)
from ..runtime.breakout_screen import DEFAULT_INTERVAL as BREAKOUT_SCREEN_INTERVAL
from ..runtime.breakout_screen import run_breakout_screens
from ..runtime.broadcast import Broadcaster
from ..runtime.enricher import AssetEnricher
from ..runtime.gamma_exposure_snapshot import (
    DEFAULT_INTERVAL as GAMMA_EXPOSURE_INTERVAL,
    run_gamma_exposure_snapshots,
)
from ..runtime.fund_holdings_refresh import (
    DEFAULT_INTERVAL as FUND_HOLDINGS_INTERVAL,
    run_fund_holdings_refresh,
)
from ..runtime.ibkr_flex_sync import FlexSyncState, run_ibkr_flex_sync
from ..runtime.ibkr_sync import run_ibkr_sync
from ..runtime.market_breadth_snapshot import (
    DEFAULT_INTERVAL as MARKET_BREADTH_INTERVAL,
    run_market_breadth_snapshots,
)
from ..runtime.options_intent import detect_options
from ..runtime.reddit_trends import (
    DEFAULT_INTERVAL as REDDIT_TREND_INTERVAL,
)
from ..runtime.reddit_trends import (
    run_reddit_trends,
    worker_status as reddit_worker_status,
)
from ..runtime.portfolio_snapshot import (
    DEFAULT_INTERVAL as SNAPSHOT_INTERVAL,
    run_portfolio_snapshots,
)
from ..runtime.portfolio_valuation import (
    build_asset_insights,
    build_diversification,
    build_value_history,
    choose_price,
    resolve_holdings,
    value_holdings,
)
from ..config import integration_summary
from ..runtime.backend_health import DEFAULT_INTERVAL as BACKEND_HEALTH_INTERVAL
from ..runtime.backend_health import DEFAULT_PATH as BACKEND_HEALTH_PATH
from ..runtime.backend_health import BackendHealth, run_heartbeat
from ..runtime.streamer import STREAM_STATUS, run_stream
from ..runtime.symbols import merge_symbols
from ..runtime.trader_evaluator import (
    DEFAULT_INTERVAL as TRADER_EVAL_INTERVAL,
    run_trader_call_evaluation,
)
from ..services.binance_service import get_gainers_losers
from ..services.cmc import get_trending_crypto
from ..services import cloudflare_access
from ..services.coin360_service import get_treemap_data
from ..services.congress_trades_service import get_congress_trades
from ..services.fund_holdings_service import get_fund_holdings, make_cusip_mapper
from ..services.insider_trades_service import get_insider_trades
from ..services.earnings_service import get_earnings_calendar, get_earnings_results
from ..schemas.earnings import EarningsCalendarResponse, EarningsResultsResponse
from ..services.events_service import get_economic_events
from ..services.fear_greed_service import get_feargreed
from ..services.fx_rates import get_fx_rates
from ..services.gamma_exposure_service import DEFAULT_SYMBOL as GAMMA_EXPOSURE_SYMBOL
from ..services.gamma_exposure_service import get_gamma_exposure
from ..services.ibkr import (
    IbkrGateway,
    gateway_control_url,
    ibkr_contract_label,
    quote_symbol,
    restart_gateway_container,
)
from ..services.ibkr_flex import flex_account_summary, flex_credentials
from ..services.macro_market import get_macro_snapshot
from ..services.market_hours_service import get_stock_market_hours
from ..services.nasdaq_service import get_halt_data
from ..services.news_digest import build_digest, get_market_news, overview_symbols
from ..services.news_service import (
    annotate_news_sentiment,
    get_company_news,
    summarize_news_sentiment,
)
from ..services.option_contract_service import get_option_contract
from ..services.options_chain_service import get_options_chain
from ..services.options_service import get_options_overview
from ..services.put_call_service import get_put_call_ratios
from ..services.price_history_service import (
    DEFAULT_RANGE as DEFAULT_HISTORY_RANGE,
    RANGE_PRESETS,
    normalize_range,
)
from ..services.reddit_service import (
    get_reddit_hot_posts,
    has_reddit_credentials,
    is_valid_subreddit_name,
)
from ..services import reddit_trends_service
from ..services.breakout_screener import CRITERIA as BREAKOUT_CRITERIA
from ..services.market_breadth_service import (
    UNIVERSE_KEYS as BREADTH_UNIVERSES,
    get_market_breadth,
)
from ..services.market_positioning_service import get_market_positioning
from ..services.world_indices_service import get_world_indices
from ..services.sector_rotation_service import get_sector_rotation
from ..services.signa import get_signa_best_trades, get_signa_live_feed, has_signa_key
from ..services.signa_flow import get_dark_pool, get_options_flow
from ..services.stock_fear_greed_service import (
    HISTORY_WINDOWS as STOCK_FEAR_GREED_WINDOWS,
    get_stock_feargreed,
    get_stock_feargreed_history,
)
from ..services.stocktwits_service import get_stocktwits_data
from ..services.trader_scoring import extract_calls
from ..services.spy_heatmap_service import get_spy_heatmap
from ..services.unusual_whales import summarize_spy_sectors
from ..schemas.heatmap import SectorOverviewResponse, SpyHeatmapResponse
from ..services.extended_hours_service import (
    get_snapshot as get_extended_hours_snapshot,
)
from ..services.market_movers_service import (
    CATEGORIES as MOVERS_CATEGORIES,
    MARKETS as MOVERS_MARKETS,
    get_market_movers,
)
from ..services.market_movers_service import get_movers as get_market_movers_multi

with suppress(Exception):
    from dotenv import load_dotenv

    # Keep existing process env (for Docker/Compose) authoritative.
    load_dotenv(
        dotenv_path=Path(__file__).resolve().parents[2] / ".env", override=False
    )

ENGINE = create_engine(os.getenv("DB_URL", "sqlite+aiosqlite:///./data.db"))
Session = async_sessionmaker(ENGINE, expire_on_commit=False)
REPO = TweetRepo(Session)
PORTFOLIO_REPO = PortfolioRepo(Session)
IBKR_REPO = IbkrRepo(Session)
TRADER_CALL_REPO = TraderCallRepo(Session)
REDDIT_TREND_REPO = RedditTrendRepo(Session)
GAMMA_EXPOSURE_REPO = GammaExposureRepo(Session)
CUSIP_TICKER_REPO = CusipTickerRepo(Session)
MARKET_BREADTH_REPO = MarketBreadthRepo(Session)
ADVISOR_REPO = AdvisorRepo(Session)
BREAKOUT_REPO = BreakoutRepo(Session)
BROADCAST = Broadcaster()
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.INFO)
logging.getLogger("httpcore").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_started = time.perf_counter()
    logger.info("[startup] initializing application")

    # First, so a run that dies while loading its models is on record too.
    backend_health = BackendHealth(
        os.getenv("BACKEND_HEALTH_PATH", BACKEND_HEALTH_PATH)
    )
    backend_health.start()
    app.state.backend_health = backend_health
    heartbeat_task = asyncio.create_task(
        run_heartbeat(
            backend_health,
            interval=int(os.getenv("BACKEND_HEALTH_INTERVAL", BACKEND_HEALTH_INTERVAL)),
        )
    )

    await init_db(ENGINE)
    app.state.API_KEY = os.getenv("API_KEY", "")
    app.state.http_client = httpx.AsyncClient()

    sentiment_model: FinTwitSentiment | None = FinTwitSentiment()
    try:
        await sentiment_model.warmup()
    except Exception as exc:
        logger.warning("[startup] sentiment model warmup failed: %r", exc)
        sentiment_model = None

    app.state.sentiment_model = sentiment_model

    options_recognizer: OptionsRecognizer | None = None
    if options_ner_enabled():
        options_recognizer = OptionsRecognizer()
        try:
            await options_recognizer.warmup()
        except Exception as exc:
            logger.warning(
                "[startup] options recognizer warmup failed, falling back to "
                "the regex heuristic: %r",
                exc,
            )
            options_recognizer = None

    app.state.options_recognizer = options_recognizer

    # start background stream: persist THEN broadcast
    task = asyncio.create_task(
        run_stream(
            REPO, BROADCAST, sentiment_model, TRADER_CALL_REPO, options_recognizer
        )
    )

    # start IBKR sync worker if enabled
    ibkr_task: asyncio.Task | None = None
    if os.getenv("IBKR_ENABLED", "").lower() in ("1", "true", "yes"):
        gateway = IbkrGateway()
        app.state.ibkr_gateway = gateway
        ibkr_interval = int(os.getenv("IBKR_SYNC_INTERVAL", "60"))
        gateway.sync_interval = ibkr_interval
        ibkr_task = asyncio.create_task(
            run_ibkr_sync(IBKR_REPO, gateway, interval=ibkr_interval)
        )
        logger.info(
            "[ibkr] sync worker started (gateway=%s interval=%ds)",
            gateway.address,
            ibkr_interval,
        )
    else:
        app.state.ibkr_gateway = None

    # The Flex statement works without the Gateway, so it has its own switch.
    flex_task: asyncio.Task | None = None
    app.state.ibkr_flex = None
    if (credentials := flex_credentials()) is not None:
        flex_state = FlexSyncState(
            interval=int(os.getenv("IBKR_FLEX_INTERVAL", "21600"))
        )
        app.state.ibkr_flex = flex_state
        flex_task = asyncio.create_task(
            run_ibkr_flex_sync(
                IBKR_REPO, *credentials, flex_state, app.state.ibkr_gateway
            )
        )
        logger.info(
            "[ibkr-flex] sync worker started (interval=%ds)", flex_state.interval
        )

    snapshot_interval = int(os.getenv("PORTFOLIO_SNAPSHOT_INTERVAL", SNAPSHOT_INTERVAL))
    snapshot_task = asyncio.create_task(
        run_portfolio_snapshots(PORTFOLIO_REPO, IBKR_REPO, interval=snapshot_interval)
    )
    logger.info("[portfolio] snapshot worker started (interval=%ds)", snapshot_interval)

    trader_eval_interval = int(os.getenv("TRADER_EVAL_INTERVAL", TRADER_EVAL_INTERVAL))
    trader_eval_task = asyncio.create_task(
        run_trader_call_evaluation(
            Session, TRADER_CALL_REPO, interval=trader_eval_interval
        )
    )
    logger.info(
        "[trader-eval] call evaluation worker started (interval=%ds)",
        trader_eval_interval,
    )

    advisor_eval_interval = int(
        os.getenv("ADVISOR_EVAL_INTERVAL", ADVISOR_EVAL_INTERVAL)
    )
    advisor_eval_task = asyncio.create_task(
        run_advisor_evaluation(ADVISOR_REPO, interval=advisor_eval_interval)
    )
    logger.info(
        "[advisor-eval] journal grading worker started (interval=%ds)",
        advisor_eval_interval,
    )

    reddit_task: asyncio.Task | None = None
    if os.getenv("REDDIT_TRENDS_ENABLED", "1").lower() in ("1", "true", "yes"):
        reddit_interval = int(os.getenv("REDDIT_TREND_INTERVAL", REDDIT_TREND_INTERVAL))
        reddit_task = asyncio.create_task(
            run_reddit_trends(
                REDDIT_TREND_REPO,
                interval=reddit_interval,
                window_hours=float(os.getenv("REDDIT_TREND_WINDOW_HOURS", "24")),
            )
        )
        logger.info(
            "[reddit-trends] worker started (interval=%ds)",
            reddit_interval,
        )

    gamma_exposure_interval = int(
        os.getenv("GAMMA_EXPOSURE_INTERVAL", GAMMA_EXPOSURE_INTERVAL)
    )
    gamma_exposure_tasks = [
        asyncio.create_task(
            run_gamma_exposure_snapshots(
                GAMMA_EXPOSURE_REPO,
                symbol=symbol,
                interval=gamma_exposure_interval,
            )
        )
        for symbol in (GAMMA_EXPOSURE_SYMBOL, "QQQ")
    ]
    logger.info(
        "[gamma-exposure] SPY/QQQ snapshot workers started (interval=%ds)",
        gamma_exposure_interval,
    )

    fund_holdings_interval = int(
        os.getenv("FUND_HOLDINGS_INTERVAL", FUND_HOLDINGS_INTERVAL)
    )
    fund_holdings_task = asyncio.create_task(
        run_fund_holdings_refresh(
            app.state.http_client, CUSIP_TICKER_REPO, interval=fund_holdings_interval
        )
    )
    logger.info(
        "[fund-holdings] refresh worker started (interval=%ds)",
        fund_holdings_interval,
    )

    market_breadth_interval = int(
        os.getenv("MARKET_BREADTH_INTERVAL", MARKET_BREADTH_INTERVAL)
    )
    market_breadth_task = asyncio.create_task(
        run_market_breadth_snapshots(
            MARKET_BREADTH_REPO, interval=market_breadth_interval
        )
    )
    logger.info(
        "[market-breadth] snapshot worker started (interval=%ds)",
        market_breadth_interval,
    )

    breakout_interval = int(
        os.getenv("BREAKOUT_SCREEN_INTERVAL", BREAKOUT_SCREEN_INTERVAL)
    )
    breakout_task = None
    if breakout_interval > 0:
        breakout_task = asyncio.create_task(
            run_breakout_screens(BREAKOUT_REPO, interval=breakout_interval)
        )
        logger.info(
            "[breakouts] screener worker started (interval=%ds)", breakout_interval
        )

    try:
        logger.info(
            "[startup] application ready in %.2fs",
            time.perf_counter() - startup_started,
        )
        logger.info("[startup] integrations: %s", integration_summary())
        yield
    finally:
        # Before anything that can hang: Docker kills a slow shutdown, and that
        # must not read as a crash on the next start.
        backend_health.stop()
        logger.info("[shutdown] stopping background workers")
        heartbeat_task.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat_task
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        snapshot_task.cancel()
        with suppress(asyncio.CancelledError):
            await snapshot_task
        trader_eval_task.cancel()
        with suppress(asyncio.CancelledError):
            await trader_eval_task
        advisor_eval_task.cancel()
        with suppress(asyncio.CancelledError):
            await advisor_eval_task
        for gamma_task in gamma_exposure_tasks:
            gamma_task.cancel()
        for gamma_task in gamma_exposure_tasks:
            with suppress(asyncio.CancelledError):
                await gamma_task
        fund_holdings_task.cancel()
        with suppress(asyncio.CancelledError):
            await fund_holdings_task
        market_breadth_task.cancel()
        with suppress(asyncio.CancelledError):
            await market_breadth_task
        if breakout_task is not None:
            breakout_task.cancel()
            with suppress(asyncio.CancelledError):
                await breakout_task
        if reddit_task is not None:
            reddit_task.cancel()
            with suppress(asyncio.CancelledError):
                await reddit_task
            await reddit_trends_service.close()
        if flex_task is not None:
            flex_task.cancel()
            with suppress(asyncio.CancelledError):
                await flex_task
        if ibkr_task is not None:
            ibkr_task.cancel()
            with suppress(asyncio.CancelledError):
                await ibkr_task
            if app.state.ibkr_gateway is not None:
                app.state.ibkr_gateway.stop()
        await app.state.http_client.aclose()
        close_shared_pool()


# The schema lives under /api/ so it is reachable through the frontend's nginx
# (which only proxies /api/*) and so through the Cloudflare tunnel, where the
# MCP server (app/mcp_server.py) reads it to discover the endpoints.
app = FastAPI(
    title="X Stream API",
    lifespan=lifespan,
    openapi_url="/api/openapi.json",
    docs_url="/api/docs",
    redoc_url=None,
)

from .advisor import router as advisor_router  # noqa: E402
from .overview import router as overview_router  # noqa: E402
from .research import router as research_router  # noqa: E402
from .traders import router as traders_router  # noqa: E402

app.include_router(advisor_router)
app.include_router(overview_router)
app.include_router(research_router)
app.include_router(traders_router)


@app.get("/api/posts")
async def list_posts(
    limit: int = Query(200, ge=1, le=2000),
    before_id: int | None = Query(default=None, ge=1),
    since_hours: int | None = Query(default=None, ge=1, le=168),
    options_only: bool = Query(default=False),
    _=Depends(api_key_dep),
):
    if since_hours is None:
        return await REPO.latest(limit, before_id=before_id, options_only=options_only)

    return await REPO.latest(
        limit,
        before_id=before_id,
        options_only=options_only,
        since_hours=since_hours,
    )


@app.get("/api/stream")
async def stream(options_only: bool = Query(default=False), _=Depends(api_key_dep)):
    async def gen():
        q = await BROADCAST.subscribe()
        try:
            while True:
                item = await q.get()
                if options_only and item.get("is_options_tweet") is not True:
                    continue
                yield f"data: {json.dumps(item, default=str)}\n\n"
        finally:
            await BROADCAST.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/fear-greed")
async def fear_greed(_=Depends(api_key_dep)):
    data = await get_feargreed()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/events/economic")
async def economic_events(
    request: Request,
    limit: int = Query(25, ge=1, le=100),
    _=Depends(api_key_dep),
):
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_economic_events(client, limit=limit)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/forex/macro")
async def forex_macro(_=Depends(api_key_dep)):
    data = await get_macro_snapshot()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/fx/rates")
async def fx_rates(_=Depends(api_key_dep)):
    data = await get_fx_rates()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stock-halts")
async def stock_halts(request: Request, _=Depends(api_key_dep)):
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_halt_data(client)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/earnings/calendar", response_model=EarningsCalendarResponse)
async def earnings_calendar(
    request: Request,
    days: int = Query(7, ge=1, le=14),
    limit_per_day: int = Query(10, ge=1, le=50),
    _=Depends(api_key_dep),
):
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_earnings_calendar(client, days=days, limit_per_day=limit_per_day)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/earnings/results", response_model=EarningsResultsResponse)
async def earnings_results(
    request: Request,
    days: int = Query(5, ge=1, le=14),
    limit: int = Query(30, ge=1, le=100),
    _=Depends(api_key_dep),
):
    """Reported EPS vs consensus over the last `days` weekdays (fintwit-bot #296)."""
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_earnings_results(client, days=days, limit=limit)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/congress-trades")
async def congress_trades(
    request: Request,
    politician: str | None = Query(default=None, max_length=80),
    stocks_only: bool = Query(default=True),
    limit: int = Query(50, ge=1, le=300),
    _=Depends(api_key_dep),
):
    """Recent trades disclosed by members of Congress (fintwit-bot issue #632).

    Read from Quiver's public congress-trading page; see
    `congress_trades_service` for the fields and caveats.
    """
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_congress_trades(
        client, politician=politician, stocks_only=stocks_only, limit=limit
    )
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/insider-trades")
async def insider_trades(
    request: Request,
    days: int = Query(30, ge=1, le=365),
    min_value: int = Query(25_000, ge=0),
    ticker: str | None = Query(default=None, max_length=12),
    side: str | None = Query(default=None, pattern="^(buy|sell)$"),
    limit: int = Query(100, ge=1, le=5000),
    _=Depends(api_key_dep),
):
    """Open-market stock purchases and sales by company insiders (SEC Form 4).

    Read from OpenInsider's screener; see `insider_trades_service` for the
    fields and caveats.
    """
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_insider_trades(
        client, days=days, min_value=min_value, ticker=ticker, side=side, limit=limit
    )
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/fund-holdings")
async def fund_holdings(request: Request, _=Depends(api_key_dep)):
    """Well-known funds' latest 13F holdings and what they bought and sold.

    From SEC EDGAR, tickers via OpenFIGI; see `fund_holdings_service`. A
    background worker keeps it warm, so this answers from cache once the
    first build is done.
    """
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_fund_holdings(client, make_cusip_mapper(client, CUSIP_TICKER_REPO))
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/binance/gainers-losers")
async def binance_gainers_losers(request: Request, _=Depends(api_key_dep)):
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_gainers_losers(client)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocktwits")
async def stocktwits(
    request: Request, keyword: str = Query("ts"), _=Depends(api_key_dep)
):
    if keyword not in ["ts", "m_day", "wl_ct_day"]:
        raise HTTPException(status_code=400, detail="Invalid keyword")
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_stocktwits_data(client, keyword)
    if data is None:
        # StockTwits can intermittently block requests; return empty payload to avoid UI hard-fail.
        return []
    return data


@app.get("/api/options/overview")
async def options_overview(
    request: Request,
    symbols: str | None = Query(default=None),
    _=Depends(api_key_dep),
):
    client: httpx.AsyncClient = request.app.state.http_client
    parsed_symbols = None
    if symbols:
        parsed_symbols = [
            part.strip().upper() for part in symbols.split(",") if part.strip()
        ]

    data = await get_options_overview(client, parsed_symbols)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/options/put-call")
async def options_put_call(request: Request, _=Depends(api_key_dep)):
    """Cboe total, equity and index put/call ratios (fintwit-bot issue #738).

    The latest session's ratios with the change from the session before, a
    20-session average and history, and a fear/greed read of the equity ratio.
    """
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_put_call_ratios(client)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/options/chain")
async def options_chain(
    symbol: str = Query(...),
    expiration: str | None = Query(default=None),
    _=Depends(api_key_dep),
):
    data = await get_options_chain(symbol, expiration)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/options/contract")
async def options_contract(
    symbol: str = Query(...),
    right: str = Query(...),
    strike: float = Query(...),
    expiry: str = Query(...),
    as_of: date | None = Query(default=None),
    _=Depends(api_key_dep),
):
    """Quote for one contract a tweet names; *as_of* is the post's date."""
    data = await get_option_contract(symbol, right, strike, expiry, as_of)
    if data is None:
        raise HTTPException(status_code=404, detail="Contract not found")
    return data


@app.get("/api/options/gamma-exposure")
async def options_gamma_exposure(
    symbol: str = Query(default=GAMMA_EXPOSURE_SYMBOL),
    _=Depends(api_key_dep),
):
    """Live dealer gamma exposure estimate and current regime for ``symbol``.

    Computed on request from the options chain (see
    `gamma_exposure_service` for the Black-Scholes estimate this is built
    on); the stored history is served separately from `/history` since it
    tracks the worker's periodic snapshots rather than this live value.
    """
    data = await get_gamma_exposure(symbol)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/options/gamma-exposure/history")
async def options_gamma_exposure_history(
    symbol: str = Query(default=GAMMA_EXPOSURE_SYMBOL),
    days: int = Query(30, ge=1, le=365),
    _=Depends(api_key_dep),
):
    """Stored gamma exposure snapshots for ``symbol``, oldest first.

    Powers the negative-gamma-regime timeline (issue #85): each point carries
    `regime` so the UI can shade positive/negative stretches over price.
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    points = await GAMMA_EXPOSURE_REPO.list_snapshots(symbol=symbol, since=since)
    return {"symbol": symbol.upper(), "days": days, "points": points}


@app.get("/api/news/company")
async def news_company(
    request: Request,
    symbols: str = Query(...),
    limit: int = Query(default=10, ge=1, le=50),
    _=Depends(api_key_dep),
):
    """Recent headlines per symbol, each scored by FinTwitRoBERTa (issue #180).

    ``sentiment`` summarises the whole batch so the widget can say which way
    the news is leaning without the reader opening every article.
    """
    parsed_symbols = [
        part.strip().upper() for part in symbols.split(",") if part.strip()
    ]
    data = await get_company_news(parsed_symbols, limit)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    sentiment_model = getattr(request.app.state, "sentiment_model", None)
    articles = await annotate_news_sentiment(data, sentiment_model)
    return {
        "articles": articles,
        "sentiment": summarize_news_sentiment(articles),
        "source": "yfinance",
    }


@app.get("/api/news/overview")
async def news_overview(
    request: Request,
    symbols: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=100),
    stories: int = Query(default=5, ge=1, le=10),
    _=Depends(api_key_dep),
):
    """Market-wide headlines with the most important stories on top (issue #217).

    Headlines come from the Yahoo news feeds of ``symbols`` (default: the
    ``NEWS_OVERVIEW_SYMBOLS`` broad-market list). ``top_stories`` groups the
    headlines about one event and ranks the groups by coverage, recency and
    topic, with no LLM involved; see ``app/services/news_digest.py``.
    """
    parsed_symbols = [
        part.strip().upper() for part in (symbols or "").split(",") if part.strip()
    ] or overview_symbols()
    data = await get_market_news(parsed_symbols)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    sentiment_model = getattr(request.app.state, "sentiment_model", None)
    articles = await annotate_news_sentiment(data[:limit], sentiment_model)
    digest = build_digest(articles, max_stories=stories)
    return {
        "symbols": parsed_symbols,
        "top_stories": digest["top_stories"],
        "themes": digest["themes"],
        "articles": articles,
        "sentiment": summarize_news_sentiment(articles),
        "generated_at": datetime.now(timezone.utc).isoformat(),
          "source": "yahoo_finance",
    }


@app.get("/api/stocks/fear-greed")
async def stock_fear_greed(request: Request, _=Depends(api_key_dep)):
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_stock_feargreed(client)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/fear-greed/history")
async def stock_fear_greed_history(
    request: Request, days: int = 30, _=Depends(api_key_dep)
):
    if days not in STOCK_FEAR_GREED_WINDOWS:
        raise HTTPException(
            status_code=422,
            detail=f"days must be one of {list(STOCK_FEAR_GREED_WINDOWS)}",
        )
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_stock_feargreed_history(client, days)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/market-hours")
async def stock_market_hours(_=Depends(api_key_dep)):
    data = await get_stock_market_hours()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/extended-hours")
async def stocks_extended_hours(_=Depends(api_key_dep)):
    data = await get_extended_hours_snapshot(Session)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/stocks/market-movers")
async def stocks_market_movers(_=Depends(api_key_dep)):
    data = await get_market_movers()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/markets/movers")
async def markets_movers(
    market: str = Query("usa"),
    category: str = Query("gainers"),
    _=Depends(api_key_dep),
):
    if market not in MOVERS_MARKETS:
        raise HTTPException(status_code=400, detail="Invalid market")
    if category not in MOVERS_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category")
    movers = await get_market_movers_multi(market, category)
    if movers is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return {"market": market, "category": category, "movers": movers}


_SPY_HEATMAP_DATE_RANGES = [
    "one_day",
    "after_hours",
    "yesterday",
    "one_week",
    "one_month",
    "ytd",
    "one_year",
]


@app.get("/api/spy-heatmap", response_model=SpyHeatmapResponse)
async def spy_heatmap(
    request: Request,
    date: str = Query("one_day", enum=_SPY_HEATMAP_DATE_RANGES),
    _=Depends(api_key_dep),
):
    if date not in _SPY_HEATMAP_DATE_RANGES:
        raise HTTPException(status_code=400, detail="Invalid heatmap date range")
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_spy_heatmap(client, date=date)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/spy-heatmap/sectors", response_model=SectorOverviewResponse)
async def spy_heatmap_sectors(
    request: Request,
    date: str = Query("one_day", enum=_SPY_HEATMAP_DATE_RANGES),
    _=Depends(api_key_dep),
):
    if date not in _SPY_HEATMAP_DATE_RANGES:
        raise HTTPException(status_code=400, detail="Invalid heatmap date range")
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_spy_heatmap(client, date=date)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return {
        "sectors": summarize_spy_sectors(data),
        "source": data["source"],
        "as_of": data["as_of"],
        "stale": data["stale"],
    }


_SECTOR_ROTATION_TIMEFRAMES = ["daily", "weekly"]


@app.get("/api/sector-rotation")
async def sector_rotation(
    timeframe: str = Query("daily", enum=_SECTOR_ROTATION_TIMEFRAMES),
    _=Depends(api_key_dep),
):
    return await get_sector_rotation(timeframe=timeframe)


@app.get("/api/market/positioning")
async def market_positioning(_=Depends(api_key_dep)):
    """Hedge-fund futures positioning, CTA trigger levels and breadth (issue #82).

    See `market_positioning_service` for the data sources and how each
    estimate is built. A section is ``null`` when its source failed.
    """
    data = await get_market_positioning()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/market/breadth")
async def market_breadth(_=Depends(api_key_dep)):
    """How many index members take part in the move, per index and S&P sector.

    Advancers vs. decliners, the share above their 20/50/200-day averages and
    new 52-week highs/lows for the S&P 500, Nasdaq 100 and Russell 2000; see
    `market_breadth_service`.
    """
    data = await get_market_breadth()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/market/breadth/history")
async def market_breadth_history(
    universe: str = Query(default="spx"),
    days: int = Query(180, ge=5, le=730),
    _=Depends(api_key_dep),
):
    """Stored daily breadth for one index, oldest session first.

    Recorded by the market breadth worker, so history starts when the app
    first ran with it.
    """
    key = universe.lower()
    if key not in BREADTH_UNIVERSES:
        raise HTTPException(
            status_code=400,
            detail=f"universe must be one of {', '.join(BREADTH_UNIVERSES)}",
        )
    since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    points = await MARKET_BREADTH_REPO.list_sessions(key, since=since)
    return {"universe": key, "days": days, "points": points}


@app.get("/api/stocks/breakouts")
async def stock_breakouts(_=Depends(api_key_dep)):
    """Stocks that just entered a weekly stage-2 uptrend (above a rising
    30-week average) with relative strength and volume behind the move.

    The latest screener run: ``breakouts`` pass every check, best first;
    ``watch`` are fresh stage-2 entries missing one (``failed`` says which).
    ``run`` is ``null`` until the worker's first pass has finished.
    """
    latest = await BREAKOUT_REPO.latest()
    if latest is None:
        return {
            "run": None,
            "breakouts": [],
            "watch": [],
            "criteria": BREAKOUT_CRITERIA,
        }
    return {**latest, "criteria": BREAKOUT_CRITERIA}


@app.get("/api/stocks/breakouts/history")
async def stock_breakouts_history(
    days: int = Query(90, ge=1, le=730),
    symbol: str | None = Query(default=None),
    _=Depends(api_key_dep),
):
    """Every breakout the screener flagged in the last ``days``, newest first,
    with the price when flagged and the return since (its track record)."""
    rows = await BREAKOUT_REPO.flagged(days=days, symbol=symbol)
    returns = [
        r["return_since_flag_pct"]
        for r in rows
        if r.get("return_since_flag_pct") is not None
    ]
    summary = {
        "flagged": len(rows),
        "with_return": len(returns),
        "avg_return_pct": round(sum(returns) / len(returns), 2) if returns else None,
        "win_rate_pct": (
            round(100 * sum(1 for r in returns if r > 0) / len(returns), 1)
            if returns
            else None
        ),
    }
    return {"days": days, "summary": summary, "signals": rows}


@app.get("/api/market/world-indices")
async def world_indices(_=Depends(api_key_dep)):
    """Overseas index moves grouped by region, to read the US open (issue #218).

    Asia-Pacific and Europe cash indices with each exchange's session state,
    then US index futures, plus the average move of the chip-heavy indices
    (Nikkei, KOSPI, TAIEX, AEX) as a read-through for US semiconductors.
    """
    data = await get_world_indices()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/treemap")
async def treemap(request: Request, _=Depends(api_key_dep)):
    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_treemap_data(client)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/reddit/wsb")
async def reddit_wsb(
    request: Request,
    limit: int = Query(10, ge=1, le=50),
    subreddit: str = Query("wallstreetbets"),
    _=Depends(api_key_dep),
):
    if not is_valid_subreddit_name(subreddit):
        raise HTTPException(status_code=400, detail="Invalid subreddit")

    client: httpx.AsyncClient = request.app.state.http_client
    data = await get_reddit_hot_posts(client, subreddit_name=subreddit, limit=limit)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/reddit/status")
async def reddit_source_status(_=Depends(api_key_dep)):
    """Source health only: this endpoint never triggers external collection."""
    from ..services.arctic_shift import archive_enabled, get_archive

    worker = reddit_worker_status()
    run = await REDDIT_TREND_REPO.latest_run(limit=1)
    if archive_enabled():
        archive = get_archive()
        targets = list(dict.fromkeys([
            *reddit_trends_service.default_subreddits(), *archive.health, *archive.cache,
        ]))
        status = archive.metadata(targets)
    else:
        status = {"provider": "reddit", "label": "Reddit API", "warnings": [], "state": "ok"}
    warnings = status["warnings"]
    analysis = reddit_trends_service.analysis_progress()
    if worker.get("state") == "warming_up" and worker.get("last_attempt_at"):
        started = datetime.fromisoformat(worker["last_attempt_at"])
        if (datetime.now(timezone.utc) - started).total_seconds() > 300:
            warnings.append("Reddit analysis models have been loading for over five minutes. Collection may work while trend analysis is delayed.")
    if (
        worker.get("state") == "scraping" and analysis
        and datetime.now(timezone.utc).timestamp() - analysis["last_progress_at"] > 300
    ):
        warnings.append("Local Reddit analysis has made no progress for over five minutes. Source collection may still work; the trend report is waiting for the models.")
    if worker.get("state") in ("error", "empty", "unavailable"):
        warnings.append(f"Trend refresh failed: {worker.get('last_error') or worker['state']}")
    if os.getenv("REDDIT_TRENDS_ENABLED", "1").lower() not in ("1", "true", "yes"):
        warnings.append("Automatic Reddit trend collection is turned off.")
    if run:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(run["captured_at"])).total_seconds()
        stale_after = max(1800, int(os.getenv("REDDIT_TREND_INTERVAL", "900")) * 2)
        if age > stale_after:
            warnings.append("The saved trend report is stale. Showing the last successful report until collection recovers.")
        if run.get("source", {}).get("comparison_available") is False:
            warnings.append("Trend coverage is partial; momentum and emerging labels are withheld.")
    return {
        **status, "state": "warning" if warnings else status["state"],
        "worker": worker, "analysis": analysis, "report_at": run["captured_at"] if run else None,
    }


@app.get("/api/reddit/trends")
async def reddit_trends(
    limit: int = Query(25, ge=1, le=100),
    _=Depends(api_key_dep),
):
    """Latest stored ranking of the tickers finance subreddits are discussing.

    Served from the last completed worker run rather than scraping on request:
    a scrape is several subreddit listings plus two model passes over every
    post. `available` is False when `reddit-stock-analyzer` is not installed,
    and `captured_at` is null until the first run completes — the UI needs to
    tell "nothing installed" apart from "nothing scraped yet". `worker` says
    what the background scrape is doing, so a scrape that keeps failing shows
    its error instead of reading as "not scraped yet" forever.
    """
    worker = reddit_worker_status()
    if os.getenv("REDDIT_TRENDS_ENABLED", "1").lower() not in ("1", "true", "yes"):
        worker = {**worker, "state": "disabled"}

    run = await REDDIT_TREND_REPO.latest_run(limit=limit)
    if run is None:
        return {
            "available": reddit_trends_service.is_available(),
            "captured_at": None,
            "subreddits": reddit_trends_service.default_subreddits(),
            "tickers": [],
            "worker": worker,
        }
    return {"available": True, **run, "worker": worker}


@app.get("/api/reddit/trends/{symbol}/history")
async def reddit_trend_history(
    symbol: str,
    days: int = Query(30, ge=1, le=365),
    _=Depends(api_key_dep),
):
    """One ticker's mention/sentiment history across stored runs, oldest first."""
    points = await REDDIT_TREND_REPO.ticker_history(symbol, days=days)
    return {"symbol": symbol.upper(), "days": days, "points": points}


@app.get("/api/reddit/categories")
async def reddit_categories(_=Depends(api_key_dep)):
    """The subreddit catalogue, grouped by the kind of discussion it carries."""
    return {
        "available": reddit_trends_service.is_available(),
        "default": reddit_trends_service.default_subreddits(),
        "categories": reddit_trends_service.subreddit_categories(),
    }


@app.get("/api/reddit/summary/{subreddit}")
async def reddit_subreddit_summary(
    subreddit: str,
    limit: int = Query(50, ge=1, le=100),
    _=Depends(api_key_dep),
):
    """Ticker and sentiment snapshot for one subreddit, computed on request.

    Affordable live because it is a single listing with no baseline window —
    unlike the full trend report, which the worker owns.
    """
    if not is_valid_subreddit_name(subreddit):
        raise HTTPException(status_code=400, detail="Invalid subreddit")

    try:
        return await reddit_trends_service.fetch_subreddit_summary(
            subreddit, limit=limit
        )
    except reddit_trends_service.RedditAnalyzerUnavailable:
        raise HTTPException(
            status_code=503,
            detail="Reddit trend analysis is not available in this deployment",
        ) from None
    except Exception as exc:
        logger.warning("[reddit-trends] subreddit summary failed: %r", exc)
        raise HTTPException(status_code=503, detail="Service Unavailable") from None


@app.get("/api/integrations/status")
async def integrations_status(_=Depends(api_key_dep)):
    """Whether user-supplied third-party integrations are configured.

    The frontend uses this to hide sections (Signa, Reddit) that need a
    self-hosted user's own API keys before they show any data.
    """
    from ..services.arctic_shift import archive_enabled

    return {
        "signa": has_signa_key(),
        "reddit": archive_enabled() or has_reddit_credentials(),
    }


class DebugTweet(BaseModel):
    text: str = "Test tweet"
    user_name: str = "Debug User"
    user_screen_name: str = "debuguser"
    user_img: str = ""
    tickers: list[str] = []
    hashtags: list[str] = []
    media: list[str] = []
    media_types: list[str] = []
    title: str = ""


class PortfolioPositionCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=16)
    quantity: float = Field(gt=0)
    avg_cost: float = Field(ge=0)
    broker: Literal["IBKR"] = "IBKR"
    currency: str = Field(default="USD", min_length=1, max_length=8)
    opened_at: datetime | None = None
    notes: str | None = None
    is_active: bool = True


class PortfolioPositionUpdate(BaseModel):
    symbol: str | None = Field(default=None, min_length=1, max_length=16)
    quantity: float | None = Field(default=None, gt=0)
    avg_cost: float | None = Field(default=None, ge=0)
    broker: Literal["IBKR"] | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=8)
    opened_at: datetime | None = None
    notes: str | None = None
    is_active: bool | None = None


def _normalize_portfolio_payload(payload: dict) -> dict:
    normalized = dict(payload)

    if "symbol" in normalized and normalized["symbol"] is not None:
        normalized["symbol"] = str(normalized["symbol"]).strip().upper()

    if "currency" in normalized and normalized["currency"] is not None:
        normalized["currency"] = str(normalized["currency"]).strip().upper()

    return normalized


@app.post("/api/debug/tweet")
async def debug_tweet(body: DebugTweet, request: Request):
    tickers, hashtags = merge_symbols(body.text, body.tickers, body.hashtags)
    asset_symbols = list(tickers)
    assets = []
    if asset_symbols:
        enricher = AssetEnricher()
        assets = await enricher.classify(asset_symbols)

    main_sentiment = None
    quoted_sentiment = None
    ticker_sentiment = {}
    sentiment_model = getattr(request.app.state, "sentiment_model", None)
    if sentiment_model is not None and body.text.strip():
        try:
            sentiment_parts = await sentiment_model.classify_parts(
                body.text, asset_symbols
            )
            main_sentiment = sentiment_parts.get("main")
            quoted_sentiment = sentiment_parts.get("quoted")
            ticker_sentiment = sentiment_parts.get("tickers") or {}
        except Exception as exc:
            logger.warning("[debug-tweet] sentiment classification failed: %r", exc)

    options_signal = await detect_options(
        body.text,
        None,
        getattr(request.app.state, "options_recognizer", None),
        tickers,
    )

    tweet = {
        **body.model_dump(),
        "tickers": tickers,
        "hashtags": hashtags,
        "id": int(datetime.now(timezone.utc).timestamp() * 1000),
        "url": "",
        "created_at": datetime.now(timezone.utc),
        "assets": assets,
        "replies": 0,
        "likes": 0,
        "views": 0,
        "retweets": 0,
        "sentiment_label": main_sentiment["label"] if main_sentiment else None,
        "sentiment_emoji": main_sentiment["emoji"] if main_sentiment else None,
        "sentiment_score": main_sentiment["score"] if main_sentiment else None,
        "quoted_sentiment_label": (
            quoted_sentiment["label"] if quoted_sentiment else None
        ),
        "quoted_sentiment_emoji": (
            quoted_sentiment["emoji"] if quoted_sentiment else None
        ),
        "quoted_sentiment_score": (
            quoted_sentiment["score"] if quoted_sentiment else None
        ),
        "ticker_sentiment": ticker_sentiment or None,
        "is_options_tweet": options_signal["is_options_tweet"],
        "options_context": (
            options_signal["options_context"]
            if options_signal["is_options_tweet"]
            else None
        ),
    }
    await REPO.upsert_many([tweet])
    await BROADCAST.publish(tweet)
    calls = extract_calls(tweet)
    if calls:
        await TRADER_CALL_REPO.insert_calls(calls)
    return tweet


class AccessEmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


def _normalize_access_email(email: str) -> str:
    normalized = email.strip().lower()
    local, _, domain = normalized.partition("@")
    if not local or not domain or "." not in domain or "/" in normalized:
        raise HTTPException(status_code=422, detail="Not a valid email address")
    return normalized


@app.get("/api/admin/access-emails")
async def list_access_emails(request: Request, _=Depends(api_key_dep)):
    """Who can log in to the publicly-tunneled dashboard via Cloudflare Access."""
    client: httpx.AsyncClient = request.app.state.http_client
    try:
        emails = await cloudflare_access.list_allowed_emails(client)
    except cloudflare_access.CloudflareAccessError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"emails": emails}


@app.post("/api/admin/access-emails")
async def add_access_email(
    request: Request, body: AccessEmailRequest, _=Depends(api_key_dep)
):
    client: httpx.AsyncClient = request.app.state.http_client
    email = _normalize_access_email(body.email)
    try:
        emails = await cloudflare_access.add_allowed_email(client, email)
    except cloudflare_access.CloudflareAccessError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"emails": emails}


@app.delete("/api/admin/access-emails/{email}")
async def remove_access_email(request: Request, email: str, _=Depends(api_key_dep)):
    client: httpx.AsyncClient = request.app.state.http_client
    try:
        emails = await cloudflare_access.remove_allowed_email(
            client, email.strip().lower()
        )
    except cloudflare_access.CloudflareAccessError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"emails": emails}


@app.get("/api/portfolio/positions")
async def list_portfolio_positions(
    active_only: bool | None = Query(default=None), _=Depends(api_key_dep)
):
    return await PORTFOLIO_REPO.list_positions(active_only=active_only)


@app.post("/api/portfolio/positions")
async def create_portfolio_position(
    body: PortfolioPositionCreate, _=Depends(api_key_dep)
):
    payload = _normalize_portfolio_payload(body.model_dump())
    return await PORTFOLIO_REPO.create_position(payload)


@app.patch("/api/portfolio/positions/{position_id}")
async def update_portfolio_position(
    position_id: int, body: PortfolioPositionUpdate, _=Depends(api_key_dep)
):
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        current = await PORTFOLIO_REPO.by_id(position_id)
        if current is None:
            raise HTTPException(status_code=404, detail="Position not found")
        return current

    normalized_updates = _normalize_portfolio_payload(updates)
    updated = await PORTFOLIO_REPO.update_position(position_id, normalized_updates)
    if updated is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return updated


@app.delete("/api/portfolio/positions/{position_id}")
async def delete_portfolio_position(position_id: int, _=Depends(api_key_dep)):
    deleted = await PORTFOLIO_REPO.delete_position(position_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Position not found")
    return {"ok": True, "id": position_id}


@app.get("/api/portfolio/summary")
async def portfolio_summary(_=Depends(api_key_dep)):
    positions = await PORTFOLIO_REPO.list_positions(active_only=True)
    if not positions:
        return {
            "totals": {
                "positions": 0,
                "market_value": 0.0,
                "cost_basis": 0.0,
                "unrealized_pnl": 0.0,
                "unrealized_pnl_percent": 0.0,
            },
            "positions": [],
        }

    quote_tasks = [get_stock_info(p["symbol"]) for p in positions]
    quote_results = await asyncio.gather(*quote_tasks, return_exceptions=True)

    enriched_positions: list[dict] = []
    total_market_value = 0.0
    total_cost_basis = 0.0

    for pos, quote in zip(positions, quote_results):
        quote_data = quote if isinstance(quote, dict) else None
        market_price = quote_data.get("price") if quote_data else None

        qty = float(pos["quantity"])
        avg_cost = float(pos["avg_cost"])
        cost_basis = qty * avg_cost
        market_value = qty * (
            float(market_price) if market_price is not None else avg_cost
        )
        unrealized_pnl = market_value - cost_basis
        unrealized_pnl_percent = (
            (unrealized_pnl / cost_basis * 100) if cost_basis else 0.0
        )

        total_market_value += market_value
        total_cost_basis += cost_basis

        enriched_positions.append(
            {
                **pos,
                "market_price": (
                    float(market_price) if market_price is not None else None
                ),
                "market_value": market_value,
                "cost_basis": cost_basis,
                "unrealized_pnl": unrealized_pnl,
                "unrealized_pnl_percent": unrealized_pnl_percent,
                "website": quote_data.get("website") if quote_data else None,
            }
        )

    total_pnl = total_market_value - total_cost_basis
    total_pnl_pct = (total_pnl / total_cost_basis * 100) if total_cost_basis else 0.0

    return {
        "totals": {
            "positions": len(enriched_positions),
            "market_value": total_market_value,
            "cost_basis": total_cost_basis,
            "unrealized_pnl": total_pnl,
            "unrealized_pnl_percent": total_pnl_pct,
        },
        "positions": enriched_positions,
    }


@app.get("/api/portfolio/history")
async def portfolio_history(
    range: str = Query(default=DEFAULT_HISTORY_RANGE),
    source: str = Query(default="auto"),
    _=Depends(api_key_dep),
):
    """Portfolio value over time for the requested range.

    Values are reconstructed from each holding's historical closes and
    overridden by stored snapshots wherever one exists for that day. They
    include the net proceeds of trades, so a sale does not read as a loss.
    """
    range_key = normalize_range(range)
    resolved_source, holdings = await resolve_holdings(
        PORTFOLIO_REPO, IBKR_REPO, source
    )

    if not holdings:
        return {
            "source": resolved_source,
            "range": range_key,
            "available_ranges": list(RANGE_PRESETS),
            "holdings": [],
            "points": [],
            "cost_basis": 0.0,
            "trade_proceeds": 0.0,
            "start_value": None,
            "end_value": None,
            "change": None,
            "change_percent": None,
            "missing_symbols": [],
        }

    snapshots = await PORTFOLIO_REPO.list_snapshots(source=resolved_source)
    valuation = await value_holdings(holdings)
    history = await build_value_history(
        holdings,
        range_key,
        snapshots=snapshots,
        live_totals=valuation["totals"],
        live_positions=valuation["positions"],
    )

    return {
        "source": resolved_source,
        "available_ranges": list(RANGE_PRESETS),
        "holdings": [h["symbol"] for h in holdings],
        "totals": valuation["totals"],
        **history,
    }


@app.get("/api/portfolio/insights")
async def portfolio_insights(
    source: str = Query(default="auto"),
    _=Depends(api_key_dep),
):
    """Per-asset context and portfolio-level balance: ATH/ATL distance,
    52-week range, sector allocation and holding/sector concentration."""
    resolved_source, holdings = await resolve_holdings(
        PORTFOLIO_REPO, IBKR_REPO, source
    )

    if not holdings:
        empty_diversification = await build_diversification([])
        return {
            "source": resolved_source,
            "totals": {
                "positions": 0,
                "market_value": 0.0,
                "cost_basis": 0.0,
                "unrealized_pnl": 0.0,
                "unrealized_pnl_percent": 0.0,
            },
            "positions": [],
            "highlights": [],
            **empty_diversification,
        }

    valuation = await value_holdings(holdings)
    positions = await build_asset_insights(valuation["positions"])
    diversification = await build_diversification(valuation["positions"])

    highlights = [
        {
            "symbol": position["symbol"],
            "code": flag["code"],
            "label": flag["label"],
            "tone": flag["tone"],
            "weight_percent": position.get("weight_percent"),
        }
        for position in positions
        for flag in ((position.get("stats") or {}).get("flags") or [])
    ]

    return {
        "source": resolved_source,
        "totals": valuation["totals"],
        "positions": positions,
        "highlights": highlights,
        **diversification,
    }


@app.get("/api/x/status")
async def x_status(_=Depends(api_key_dep)):
    """Whether the X timeline stream is configured and authenticating."""
    return dict(STREAM_STATUS)


@app.get("/api/backend/status")
async def backend_status(request: Request, _=Depends(api_key_dep)):
    """Uptime, unexpected restarts and peak memory of the backend itself."""
    health: BackendHealth | None = getattr(request.app.state, "backend_health", None)
    if health is None:
        raise HTTPException(status_code=503, detail="Heartbeat is not running")
    return health.snapshot()


@app.get("/api/ibkr/status")
async def ibkr_status(request: Request, _=Depends(api_key_dep)):
    gateway: IbkrGateway | None = request.app.state.ibkr_gateway
    flex_state: FlexSyncState | None = getattr(request.app.state, "ibkr_flex", None)
    flex = flex_state.as_dict() if flex_state else {"configured": False}
    if gateway is None:
        return {
            "configured": False,
            "connected": False,
            "state": "off",
            "relogin_available": False,
            "last_sync": None,
            "last_error": None,
            "flex": flex,
        }
    state = gateway.state()
    return {
        "flex": flex,
        "configured": True,
        # Only a session that is syncing counts: the socket to the Gateway
        # stays open after IBKR logs it out.
        "connected": state == "ok",
        "state": state,
        "relogin_available": gateway_control_url() is not None,
        "last_sync": gateway.last_sync.isoformat() if gateway.last_sync else None,
        "last_error": gateway.last_error,
    }


_RELOGIN_COOLDOWN = timedelta(minutes=2)


@app.post("/api/ibkr/relogin")
async def ibkr_relogin(request: Request, _=Depends(api_key_dep)):
    """Restart the IB Gateway so it logs in again and sends a 2FA prompt."""
    gateway: IbkrGateway | None = request.app.state.ibkr_gateway
    if gateway is None:
        raise HTTPException(status_code=409, detail="IBKR is not enabled")
    if gateway_control_url() is None:
        raise HTTPException(
            status_code=503,
            detail="Re-login needs IBKR_GATEWAY_CONTROL_URL (see docs/configuration.md)",
        )
    now = datetime.now(timezone.utc)
    previous = gateway.relogin_requested_at
    if previous is not None and now - previous < _RELOGIN_COOLDOWN:
        raise HTTPException(
            status_code=429, detail="A re-login was requested less than 2 minutes ago"
        )
    # Claimed before the (slow) restart so a double click cannot restart twice.
    gateway.relogin_requested_at = now
    try:
        await restart_gateway_container()
    except httpx.HTTPError as exc:
        gateway.relogin_requested_at = previous
        logger.error("[ibkr] gateway restart failed: %r", exc)
        raise HTTPException(
            status_code=502, detail=f"Gateway restart failed: {exc}"
        ) from exc
    logger.info("[ibkr] gateway restarted from the dashboard; awaiting 2FA")
    return {"state": gateway.state()}


@app.get("/api/ibkr/positions")
async def ibkr_positions(_=Depends(api_key_dep)):
    """IBKR positions valued like the IBKR app.

    IBKR's own mark wins while the gateway is syncing; otherwise stocks fall
    back to a live Yahoo quote on the matching listing (``ARKG.L`` for LSE
    ``ARKG``). Options and other derivatives only have IBKR's mark.
    """
    positions = await IBKR_REPO.list_positions()
    if not positions:
        return []

    symbols = sorted({qs for p in positions if (qs := quote_symbol(p))})
    quote_results = await asyncio.gather(
        *(get_stock_info(qs) for qs in symbols), return_exceptions=True
    )
    quote_map = {qs: q for qs, q in zip(symbols, quote_results) if isinstance(q, dict)}

    enriched = []
    for p in positions:
        qs = quote_symbol(p)
        quote = quote_map.get(qs) if qs else None
        raw_price = quote.get("price") if quote else None
        market_price, price_source = choose_price(
            p, float(raw_price) if raw_price is not None else None
        )

        qty = float(p["quantity"])
        # IBKR's avg cost already includes the contract multiplier.
        cost_basis = qty * float(p["avg_cost"])
        multiplier = float(p.get("multiplier") or 1.0)
        if price_source.startswith("ibkr") and p.get("ibkr_market_value") is not None:
            market_value = float(p["ibkr_market_value"])
        elif market_price is not None:
            market_value = qty * market_price * multiplier
        else:
            market_value = cost_basis
        unrealized_pnl = market_value - cost_basis
        enriched.append(
            {
                **p,
                "quote_symbol": qs,
                "description": ibkr_contract_label(p),
                "market_price": market_price,
                "price_source": price_source,
                "market_value": market_value,
                "cost_basis": cost_basis,
                "unrealized_pnl": unrealized_pnl,
                "unrealized_pnl_percent": (
                    unrealized_pnl / cost_basis * 100 if cost_basis else 0.0
                ),
            }
        )
    return enriched


@app.get("/api/ibkr/trades")
async def ibkr_trades(
    limit: int = Query(50, ge=1, le=200),
    before_id: int | None = Query(default=None),
    min_value: float = Query(100.0, ge=0),
    _=Depends(api_key_dep),
):
    return await IBKR_REPO.list_trades(
        limit=limit, before_id=before_id, min_value=min_value
    )


@app.get("/api/ibkr/account")
async def ibkr_account(request: Request, _=Depends(api_key_dep)):
    """Account values: live from the Gateway, else the last Flex statement.

    Flex values carry ``as_of`` (the statement day) and ``source: "flex"``.
    """
    gateway: IbkrGateway | None = request.app.state.ibkr_gateway
    summary: dict = {}
    if gateway is not None and gateway.is_connected():
        summary = await gateway.get_account_summary()
        if summary and gateway.state() == "ok":
            return summary
    return flex_account_summary(await IBKR_REPO.latest_equity()) or summary


@app.get("/api/ibkr/equity")
async def ibkr_equity(days: int = Query(365, ge=1, le=3650), _=Depends(api_key_dep)):
    """Daily account value (cash, stock, options, total) from Flex statements."""
    since = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    return await IBKR_REPO.list_equity(since=since)


@app.get("/api/trending-crypto")
async def trending_crypto(_=Depends(api_key_dep)):
    data = await get_trending_crypto()
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/signa/best-trades")
async def signa_best_trades(
    limit: int = Query(100, ge=1, le=250),
    _=Depends(api_key_dep),
):
    # Public getsigna.ai signals feed (tier 1/2; tier 3 is gated server-side).
    return await get_signa_best_trades(limit=limit)


@app.get("/api/signa/live-feed")
async def signa_live_feed(
    limit: int = Query(1500, ge=1, le=15000),
    _=Depends(api_key_dep),
):
    # Public getsigna.ai raw per-model live feed; only directional
    # (BUY/SELL/SHORT) signals are returned — AVOID/HOLD/WATCH are dropped.
    return await get_signa_live_feed(limit=limit)


def _require_signa_key() -> None:
    if not has_signa_key():
        raise HTTPException(
            status_code=503, detail="Signa options flow needs SIGNA_KEY to be set"
        )


@app.get("/api/signa/options-flow")
async def signa_options_flow(
    symbol: str | None = Query(None, max_length=20),
    _=Depends(api_key_dep),
):
    """Unusual options flow from Signa (Unusual Whales), about the last day.

    With ``symbol``: that symbol's scored and large trades. Without: the
    market's, with every symbol's summary under ``by_symbol`` and the
    biggest bullish/bearish/call-buying names ranked. Needs ``SIGNA_KEY``.
    """
    _require_signa_key()
    data = await get_options_flow(symbol)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data


@app.get("/api/signa/dark-pool")
async def signa_dark_pool(
    symbol: str = Query(..., min_length=1, max_length=20),
    _=Depends(api_key_dep),
):
    """The latest dark pool prints for a symbol: notional and whether they
    printed at the ask (buyers) or the bid (sellers). Needs ``SIGNA_KEY``."""
    _require_signa_key()
    data = await get_dark_pool(symbol)
    if data is None:
        raise HTTPException(status_code=503, detail="Service Unavailable")
    return data
