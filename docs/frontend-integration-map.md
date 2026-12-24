# Frontend Integration Map

Local QQQ gamma wiring (2026-11-05): Options → SPY `GammaExposureWidget` → QQQ `GammaExposureWidget` → remaining options panels. Each gamma widget has its own error boundary and calls `useGammaExposure` with its explicit symbol, using the existing snapshot/history endpoints. QQQ receives the same spot, net/call/put GEX, zero-gamma level and regime-history view. Its timeline appears after enough QQQ snapshots have accumulated; SPY history is not reused.

Local market-news fix (2026-11-05): `NewsOverviewWidget` → GET `/api/news/overview` → `news_digest.get_market_news` → the existing company-news fetcher, including Yahoo RSS fallback. The Market briefing receives the usual article/digest payload even when yfinance is unavailable; no additional browser polling or background work is added.

`RedditSourceNotice` also displays `/api/reddit/status.analysis` batch progress (`new_done/new_total`, cached posts). Model loading and stopped analysis progress turn the notice amber after five minutes. Expensive analysis is reused across subsequent polls/worker runs through a local persistent text cache.

Local Reddit archive wiring (2026-11-05): `RedditSection` mounts `RedditSourceNotice` above both tabs → GET `/api/reddit/status` every 30 seconds. The notice always labels archive limitations and expands collection/newest-post/report/retry times; failures/stale/partial/delayed sources turn amber. `useRedditTrends` and `useRedditWsb` poll every minute, retaining last-good results with warnings after failures. `RedditTrendsCard` hides comparisons for partial archive coverage. Existing post/media rendering is reused for newest archived submissions, with original Reddit links/timestamps. Archive source/cache state is owned by `app/services/arctic_shift.py`; local sentiment still uses `reddit-stock-analyzer`.

Last updated: 2026-09-28 (portfolio page cleanup + display currency, issue #187)

## Mounted in `App.tsx` Today

Infrastructure wiring note:

- Frontend Nginx proxy now uses Docker DNS dynamic re-resolution for backend upstream (`backend:7999`) on `/api/*` and `/api/stream`, preventing stale-upstream `502` behavior after backend container restarts.

Route-level sections:

- Non-home, non-admin, non-signa routes (`/crypto`, `/stocks`, `/forex`, `/options`, `/portfolio`)
  - `MentionHeatmap` (route-scoped `assetKind`: `CRYPTO` for `/crypto`, `FOREX` for `/forex`, `EQUITY` for `/stocks` and `/portfolio`, `all` for `/options`)
  - Backend-aggregated mention/sentiment/price data from `/api/overview/mention-heat`, reactive to sidebar user filtering.
  - Replaces the old `TickerMentionsPanel` (issue #94: it duplicated the heatmap while showing less useful, client-computed stats from only the currently loaded tweet buffer).

- `/` (home) shows the trend summary (`OverviewDashboard`) instead, so no mention heatmap or `RouteSignalsPanel` is shown there.

- `/` (home)
  - `OverviewDashboard` — the trend summary, all drawn from one `/api/overview/trend-summary` request with shared asset-kind (`all`/`EQUITY`/`CRYPTO`/`FOREX`) and timeframe (`1d`/`7d`/`30d`) controls (see "Trend summary" below)
  - Tweet timeline (`useTweets` + `TweetCard`)

- `/crypto`
  - `BinanceGainersLosersWidget`
  - `TrendingCryptoWidget`
  - `TreemapWidget`
  - Tweet timeline auto-filtered to crypto signals
  - Chart-focused sort controls: Latest / Charts first / Charts only

- `/stocks`
  - `StockFearGreedWidget`
  - `StockMarketHoursBanner`
  - `StockHaltsWidget`
  - `StocktwitsWidget`
  - `MarketMoversPanel`
  - Always-visible top-10 pre-market/after-hours gainers and losers (whichever session is current), via `useMarketMovers` polling `/api/stocks/market-movers` every 5 minutes
  - `SpyHeatmapWidget`
  - `SectorOverviewWidget`
  - `SectorRotationWidget`
  - `EarningsCalendarWidget`
  - Tweet timeline auto-filtered to stock signals
  - Chart-focused sort controls: Latest / Charts first / Charts only

- `/forex`
  - `ForexMacroWidget`
  - `EconomicEventsWidget`
  - TradingView-backed US/EU yield curves, crypto indices, and stock/forex index snapshot
  - Investing high-impact macro calendar table
  - Tweet timeline auto-filtered to macro/forex signals
  - Chart-focused sort controls: Latest / Charts first / Charts only

- `/options`
  - `OptionsFlowWidget`: market-wide unusual options flow from Signa over about the last trading day (`/api/signa/options-flow`): bias badge, scored bullish/bearish and $250K+ call/put premium, the symbols with the most bullish, bearish and call-buying premium (each opens `TickerDetailModal`), and the biggest scored trades with Signa's rationale. Hidden when `/api/integrations/status` reports no Signa key.
  - `OptionsOverviewWidget`
  - Nasdaq-based options activity summary (calls/puts totals, put-call ratio, most-active contracts)
  - `OptionsChainWidget`
  - Full per-symbol options chain (strike/bid/ask/last/IV/volume/OI, ITM rows shaded) with an expiration picker, via `yfinance`, symbol entered by the user (defaults to `AAPL`)
  - Tweet timeline sourced from options-only tweet feed (`/api/posts?...&options_only=true` + `/api/stream?options_only=true`)

- `/portfolio` (issue #187: mention heat dropped, a page-wide display-currency selector added, and the IBKR trades section relabeled)
  - No `MentionHeatmap`/`RouteSignalsPanel` — unlike the other asset routes, this page is about your own holdings rather than what's trending across the timeline.
  - `CurrencyProvider` wraps the whole route, backing a `CurrencySelector` (rendered in `PortfolioValueChart`'s header) that lets `PortfolioValueChart`, `PortfolioAssetInsights`, `PortfolioDiversification`, and `PortfolioPanel` display their USD-denominated figures converted into EUR/GBP/JPY/CHF/AUD/CAD via `/api/fx/rates` (`useFxRates`). Selecting a currency is display-only — values are still stored and fetched in USD, so the conversion falls back to the raw USD figure for any currency `/api/fx/rates` couldn't quote. `IbkrPanel` is intentionally left out of this conversion: it renders IBKR's own reported account/position currency as-is.
  - `PortfolioValueChart`
  - Portfolio value over time with selectable ranges (1W/1M/3M/6M/YTD/1Y/5Y/MAX), cost-basis reference line, and a table view
  - `PortfolioAssetInsights`
  - Per-asset ATH/ATL distance, 52-week range position, and highlight badges (at/near/recently at an extreme)
  - `PortfolioDiversification`
  - Sector allocation breakdown and a holding/sector concentration score (unrated/concentrated/moderate/diversified)
  - `IbkrPanel`
  - Live IBKR account summary, open positions, and a "Recent Transactions" table (the last `/api/ibkr/trades` executions regardless of when they happened — previously mislabeled "Today's Executions" while already showing older trades, issue #187) with a full date + time per row instead of a time-only stamp. Omitted entirely (issue #169) unless `/api/ibkr/status.configured` is true — no more "not enabled" banner for a deployment with no IBKR container set up.
  - `PortfolioPanel`
  - Add/list/toggle/delete IBKR-style stock positions
  - Summary cards backed by live valuation/PnL

- `/traders`
  - `TraderLeaderboardWidget`
  - Purpose: trader credibility leaderboard (issue #72, narrowed scope). A horizon tab (1/7/30 days) over a table ranked by hit-rate, with graded-call count and signed average return. Self-contained like `/signa` — not wired into the shared tweet timeline, ticker/user filters, or the cross-route `MentionHeatmap`/`RouteSignalsPanel` block.
  - Fetches: `/api/traders/leaderboard` via `useTraderLeaderboard`.
  - `TraderDetailPanel` (issue #186): opens under the table when a leaderboard row is clicked, a handle is looked up, or the page is loaded at `/traders/<handle>` (the URL follows the selection). Shows per-horizon hit-rate cards, a Recharts scatter of each recent call's direction-signed return at the selected horizon (green worked out, red didn't), a mentioned-tickers breakdown (bull/bear split, hit-rate, avg return; tickers open `TickerDetailModal`), and the recent calls with their source tweet and a 1d/7d/30d result chip each (pending, signed return, or `n/a` when excluded as a pricing mismatch). Fetches `/api/traders/user/{screen_name}` via `useTraderDetail`.

- `/news` (issue #217)
  - `NewsOverviewWidget` — market briefing from `/api/news/overview` via `useNewsOverview`: a one-line read of the news flow (headline and outlet count, overall lean, top themes), the top five stories (lead headline, Yahoo's scraped summary, outlets and symbols covering it, theme chips, FinTwitRoBERTa lean, the other headlines about the same event), then the remaining headlines. A symbol chip loads that ticker in the company news below (sets `tickerFilter`).
  - `CompanyNewsWidget` (moved here from `/stocks`) — recent per-symbol news headlines via `yfinance`, each scored by FinTwitRoBERTa, with an overall-lean summary, sentiment split bar, sentiment timeline, and sentiment filter/sort (`NewsSentimentOverview`), defaults to `AAPL`; auto-loads whichever ticker is currently clicked/filtered app-wide (`tickerFilter`), still overridable via its own symbol input.
  - No tweet timeline, mention heatmap or `RouteSignalsPanel`.

- `/movers` (issue #79)
  - `MarketMoversExplorer`
  - Purpose: browse TradingView regular-session market movers by market and category. A market dropdown (USA/UK/India/Australia/Canada/Crypto) plus a category tab row (Gainers/Losers/Most Active/Penny Stocks) over a ranked table (symbol, name, price, change%, volume, market cap). Self-contained like `/signa` and `/traders` — not wired into the shared tweet timeline, ticker/user filters, or the cross-route `MentionHeatmap`/`RouteSignalsPanel` block.
  - Fetches: `/api/markets/movers?market=...&category=...` via `useMoversExplorer`, re-fetched on every market/category change.
  - Out of scope for this slice: forex, bonds, and futures markets — see `docs/migration-status.md` for why.

- `/reddit`
  - `RedditSection`
  - Purpose: dedicated Reddit section (issue #6), previously only surfaced as one widget on the home dashboard. Self-contained like `/signa`, `/traders` and `/movers` — not wired into the shared tweet timeline, ticker/user filters, or the cross-route `MentionHeatmap`/`RouteSignalsPanel` block.
  - Nav visibility (issue #169): this section (and `/signa`) is hidden from the sidebar, and redirects home if navigated to directly, unless `/api/integrations/status` reports its API key/credentials are configured — see `useIntegrationsStatus` in `App.tsx`.
  - Tabs: "Trends" (`RedditTrendsCard` ranked cross-subreddit ticker mentions, beside `RedditSummaryPanel` run-level analytics, both fed by one `useRedditTrends` fetch) and "Posts" (`RedditWsbWidget`, one subreddit's hot posts).
  - Subreddit filter: a `<select>` shown on the "Posts" tab, populated from `/api/reddit/categories` via `useRedditCategories` (falls back to just `wallstreetbets` while loading or when the `reddit-stock-analyzer` package isn't installed). Defaults to r/wallstreetbets; more subreddits become selectable as the catalogue is expanded.
  - Fetches: `/api/reddit/trends?limit=20`, `/api/reddit/wsb?limit=10&subreddit=...`, `/api/reddit/categories`.

- `/advisor`
  - `AdvisorPanel` (`hooks/useAdvisor.ts`)
  - Purpose: Claude market check. Shows the scorecard (`/api/advisor/scorecard`), recent scheduled checks (`/api/advisor/runs`), the decision journal (`/api/advisor/calls`, the owner's advice only) the paper strategies compared by return, win rate and 7/30-day hit rate (`/api/advisor/paper`), the backtest of the rules (`BacktestPanel`, `hooks/useBacktest.ts`, `/api/advisor/backtest`, polled every 5 s while it runs: variant table with an equity chart, the current rules' trades, the 3-year exit study and per-account 5/20-day returns vs SPY), and edits the owner's rules, watchlist, followed traders and available cash (`GET`/`PUT /api/advisor/strategy`).

- `/admin`
  - `AccessAllowlistPanel`
  - Purpose: manage the Cloudflare Access allowlist (`/api/admin/access-emails`).

- `FearGreedWidget`
  - Fetches: `/api/fear-greed`
  - Purpose: sentiment snapshot card.

- `StockFearGreedWidget`
  - Fetches: `/api/stocks/fear-greed`, `/api/stocks/fear-greed/history?days=7|30`
  - Purpose: stock market Fear & Greed index card (value + rating + day-over-day change, plus a 7d/30d history chart), mounted on `/stocks`.

- Tweet timeline (`useTweets` + `TweetCard`)
  - Fetches: `/api/posts?limit=200&since_hours=24` on initial mount, then keeps paging in 200-item batches until the selected time window is exhausted, while `/api/posts?limit=...&before_id=...` remains available for manual older-page loading, and `/api/stream` (SSE).
  - Options route variant: uses `options_only=true` on both REST + SSE feed calls so only options-classified tweets are loaded there.
  - Purpose: live timeline with native-style quote headers (quoted avatar + author + timestamp), repost attribution headers (original author identity + reposter line), subscriber-only post icons (main/repost/quoted when flagged), quote embeds, preserved body whitespace/line breaks, media, in-page image lightbox previews, compact financial cards (ticker + full name + type + linked price + last close + daily % change + optional TradingView TA rows + optional Signa signal row + optional StockTwits sentiment row, all color-coded by direction/dominant side), chart badge signals, a chart-extracted symbol/timeframe/price badge for tickerless chart tweets (issue #49), separate main/quoted sentiment badges, options-intent metadata support (`is_options_tweet`, `options_context`), portfolio-status badges (💼 Held / 🕓 Recently Held) on financial cards whose ticker matches a portfolio position, a per-ticker sentiment chip on each financial card (with a "Mixed" footer badge replacing the single post-level sentiment badge when a tweet's sentiment splits across tickers), and engagement updates.
  - Quote integration: consumes `quoted_tweet` payload from backend for quote author metadata and quote media placement (falls back to markdown inference when absent).
  - Portfolio badge integration: `App.tsx` calls `usePortfolioTickers` (fetches `/api/portfolio/positions`, polls every 5m) and passes the resulting `portfolioLookup` into every `TweetCard`. A ticker is "Held" if any position for that symbol has `is_active: true`, or "Recently Held" if its most recent closed position's `updated_at` is within the last 30 days; otherwise no badge is shown.
  - Trader credibility badge integration: `App.tsx` calls `useTraderCredibility(displayedTweets)` (batches every visible author into one `POST /api/traders/credibility` per load/scroll, 5-minute cache — mirrors `useMentionFrequency`'s batching) and passes the resulting `traderLookup` into every `TweetCard`, which renders a `TraderCredibilityBadge` (`🎯 69%`, green/red by hit-rate) next to the author's `@handle`. Renders nothing for authors without a graded track record yet.

- Sidebar filters
  - Category scope is controlled by route/section selection.
  - Subscriber-only toggle filters the active timeline to exclusive posts flagged `is_subscriber_only`.
  - Lookback controls:
    - toggle timeline window across `24h`, `48h`, and `7d` (`since_hours` values `24/48/168`),
    - display load-impact metrics (last load ms, fetched tweet count, loaded-in-memory count).
  - Ticker filters:
    - click ticker in tweet financial card,
    - type ticker manually and apply.
    - click a `MentionHeatmap` tile.
  - User filters:
    - click tweet author name/avatar,
    - type user name manually and apply.
  - Every ticker click above (financial card, cashtag, hashtag, `MentionHeatmap` tile) also opens `TickerDetailModal`, in addition to applying the sidebar ticker filter.
  - `TickerDetailModal` includes `TickerResearchPanel` under the price chart: the weekly Weinstein stage with relative strength vs SPY and the sector ETF (`/api/research/trend-stage`), analyst activity (`/api/research/analysts`: up/downgrades and target moves over 90 days, buy share vs three months ago, EPS revisions, latest actions), and, after a "Load flow and dark pool" click (each lookup spends Signa's daily quota), the symbol's options flow and dark pool lean (`/api/signa/options-flow?symbol=`, `/api/signa/dark-pool`).

- `MentionHeatmap` (route-scoped, outside `/`)
  - Source data: `/api/overview/mention-heat`, scoped by route `assetKind` and the sidebar user filter.
  - Purpose: visualize most mentioned symbols (sized by mentions, colored by sentiment, ringed by price direction) for the active scope.
  - Interaction: clicking a tile applies sidebar ticker filtering and opens `TickerDetailModal`.

- `TickerDetailModal` + `useTickerTimeseries`
  - Fetches: `/api/overview/ticker-timeseries?ticker=...&window_hours=...`.
  - Purpose: per-ticker deep dive (issue #108) — mentions-over-time chart with an average-mentions reference line, a stacked bullish/bearish/neutral bar chart, and summary stat tiles (total mentions, avg mentions/bucket, overall sentiment, price move, unique voices, chart-tagged tweets, avg engagement, asset kind).
  - Interaction: opened from `App.tsx`'s `onTickerSelect` (the same callback every ticker click site already calls), with a 24h/7d/30d window toggle; closes on the Close button, backdrop click, or Escape.
  - Mounted app-wide as a modal overlay (not a route), consistent with the existing tweet-media lightbox pattern in `TweetCard`.

- Trend summary: `OverviewDashboard` + `useTrendSummary` (`/` only)
  - Fetches: `/api/overview/trend-summary?window=1d|7d|30d&asset_kind=...` (plus the sidebar user/subscriber filters); 60-second server-side cache.
  - Purpose: what happened over the selected timeframe, at a glance. Every chart reads the same payload, and every ticker in it opens `TickerDetailModal` via the shared `onTickerClick` callback.
  - `trend/TrendHeadline` — a rule-based "what happened" summary (`utils/trendSummary.ts:buildHeadline`: biggest breakout, largest sentiment flip between the two halves of the window, new top-10 entrants, the fastest-cooling ticker, and the change in crypto's share of mentions) next to four KPI tiles (tweets, accounts, net sentiment, tickers) with sparklines and the change vs the previous window. Replaces `ActivityPulseWidget`.
  - `trend/MomentumScatter` — one bubble per top ticker: x = mention growth vs the previous window (log scale, ×0.25 to ×8), y = net sentiment, size = mentions; labelled quadrants (heating up bullish/bearish, cooling, fading); a dashed outline marks a ticker that is new this window.
  - `trend/RankRace` — mention rank of the current top 8 per time slot, ranked on a trailing sum so a single noisy slot doesn't reshuffle it; each ticker keeps a stable colour.
  - `trend/SentimentTimeline` — heatmap of the 10 most-mentioned tickers × time slots, coloured by net sentiment with opacity by mention count.
  - `trend/ChatterVsPrice` — small multiples for the top 8: the price quoted in each ticker's tweets as a line, mentions per slot as sentiment-coloured bars.
  - When the stored tweets don't reach back to the start of the previous window, a note says so, since growth figures are then inflated.

- `SectorMentionsWidget` + `useSectorMentions` (`/stocks`, fixed 24h window)
  - Fetches: `/api/overview/sector-mentions?window_hours=...` (plus the sidebar user filter).
  - Purpose: most-mentioned equity sectors (issue #104) — proportional bars ranked by the fairness-adjusted `mention_score`, top mentioned tickers per sector, expandable per-sector industry breakdown (e.g. "Technology > Semiconductors"). Equity-only: crypto/forex tickers carry no sector metadata, so it is not asset-kind scoped like the other overview widgets. Each sector/industry row also shows a fixed emoji + colour badge (via `utils/sectorStyle.ts`, shared with `AssetFundamentals`/`SectorOverviewWidget`) and a momentum badge (🔥 Hot / 📈 Rising / 📉 Cooling down / 🌱 Rarely mentioned / ➖ Steady) from the backend's `trend` field, so hot/cooling sectors are visible at a glance (issue #146).
  - Interaction: expand/collapse a sector row for its industries; clicking a ticker chip applies sidebar ticker filtering and opens `TickerDetailModal` via the shared `onTickerClick` callback.

- `SentimentShiftWidget` + `useSentimentShift` (inside `RouteSignalsPanel` on the non-home tweet routes)
  - Fetches: `/api/overview/sentiment-shift`, scoped by the route's asset kind and the sidebar user filter.
  - Purpose: rank tickers by the biggest swing in average tweet sentiment between the active window and the prior baseline, each row showing a prev→current sentiment sparkline and signed delta — surfaces sentiment momentum, not just mention volume.
  - Portfolio awareness: accepts the shared `portfolioLookup` (see below) and renders a `PortfolioTickerBadge` next to any ticker currently or recently held.

- `VolumeBaselineWidget` + `useVolumeBaseline` (inside `RouteSignalsPanel` on the non-home tweet routes)
  - Fetches: `/api/overview/volume-baseline`, same scoping as `SentimentShiftWidget`.
  - Purpose: "Unusually loud" — tickers whose mention count in the active window exceeds a multiple of their rolling baseline rate, each row showing mentions vs. baseline and the multiplier — mention-spike/anomaly detection.
  - Portfolio awareness: same `portfolioLookup` badge as `SentimentShiftWidget`.

- `HiddenGemWidget` + `useHiddenGems` (inside `RouteSignalsPanel` on the non-home tweet routes)
  - Fetches: `/api/overview/hidden-gems`, same scoping as `SentimentShiftWidget`.
  - Purpose: surface tickers being mentioned for the first time (✦ new) or resurfacing after a long gap (↩ resurface) in the active window — catches tickers before they're loud enough to rank on the main mention heatmap.
  - Portfolio awareness: same `portfolioLookup` badge as `SentimentShiftWidget`.

- `PortfolioTickerBadge` (shared by `SentimentShiftWidget`, `VolumeBaselineWidget`, `HiddenGemWidget`)
  - Consumes: the same `portfolioLookup` function (`usePortfolioTickers`, computed once in `App.tsx` and threaded through `RouteSignalsPanel`) that already badges tweet-card financial cards as 💼 Held / 🕓 Recently Held.
  - Purpose: compact emoji-only variant of the same portfolio-status signal for the tighter analytics-row layouts, so a sentiment swing, mention spike, or hidden gem on a held position is visible without leaving the route.

- `TreemapWidget` + `useTreemap`
  - Fetches: `/api/treemap`
  - Purpose: top crypto market-cap snapshot tiles.

- `TrendingCryptoWidget`
  - Fetches: `/api/trending-crypto`
  - Purpose: top searched crypto table with price and 24h change.

- `BinanceGainersLosersWidget` + `useBinanceGainersLosers`
  - Fetches: `/api/binance/gainers-losers`
  - Purpose: short-horizon crypto momentum panel with top gainers and losers from Binance USDT pairs.

- `RedditWsbWidget` + `useRedditWsb` (`/reddit`, "Posts" tab)
  - Fetches: `/api/reddit/wsb?limit=...&subreddit=...`
  - Purpose: latest hot-post radar for one subreddit: flair, headline, a Markdown-stripped description excerpt, an image/gallery/video preview thumbnail (blurred for NSFW posts), the linked domain for link posts, and author/upvotes/upvote ratio/comments/age. Subreddit is chosen via `RedditSection`'s filter, defaulting to r/wallstreetbets.

- `RedditTrendsWidget` + `useRedditTrends` (`/`, and `/reddit` "Trends" tab)
  - Fetches: `/api/reddit/trends?limit=...`
  - Purpose: what finance subreddits are talking about and which way it is moving (issue #6) — tickers ranked by `heat_score`, each row showing a mention bar (share of the loudest ticker), now/previous counts, per-ticker sentiment and smoothed momentum, with an hourly mention sparkline from the run's `timeline`, a NEW badge for a ticker absent from the previous window and an emerging/fading footer. Empty states follow the worker's `state` (models loading, scraping, failing with the error text, Reddit returned no posts, disabled), and a banner flags a failing refresh over an older stored run. Unlike the other overview widgets it ignores the dashboard's asset-kind/window/user controls: those filter tweets, and none of them apply to a subreddit scrape. Clicking a ticker opens the same `TickerDetailModal` as everywhere else.

- `RedditSummaryPanel` (`/reddit`, "Trends" tab)
  - Fetches: nothing itself; renders the trend report `RedditSection` already loaded.
  - Purpose: whole-run analytics (issue #185) — overall mood and score, a bullish/neutral/bearish stacked bar, posts in window / scraped / subreddits / tickers tiles, the rising shortlist, and a per-subreddit table (posts, share naming a ticker, sentiment, top tickers).

- `RedditSection` + `useRedditCategories` (`/reddit`)
  - Fetches: `/api/reddit/categories`
  - Purpose: tab switcher between `RedditTrendsWidget` and `RedditWsbWidget`, plus the subreddit `<select>` that drives the "Posts" tab's `subreddit` param.

- `StocktwitsWidget` + `useStocktwits`
  - Fetches: `/api/stocktwits?keyword=...`
  - Purpose: StockTwits ranking view (trending / active / watched).

- `StockMarketHoursBanner` + `useStockMarketHours`
  - Fetches: `/api/stocks/market-hours`
  - Purpose: Display current major exchange session states, including pre-market/after-hours plus explicit closure context for weekends vs holidays (with holiday name when available).

- `StockHaltsWidget` + `useStockHalts`
  - Fetches: `/api/stock-halts`
  - Purpose: Display same-day Nasdaq halt rows with halt time and resumption time context.

- `OptionsOverviewWidget` + `useOptionsOverview`
  - Fetches: `/api/options/overview` (optional `symbols` query override)
  - Purpose: Display aggregated options activity (calls, puts, put-call ratio, bullish/bearish skew, most-active contracts).

- `EconomicEventsWidget` + `useEconomicEvents`
  - Fetches: `/api/events/economic?limit=...`
  - Purpose: Display upcoming high-impact US and Euro-zone economic events with flag emojis, impact badges, and actual/forecast/previous fields.

- `ForexMacroWidget` + `useForexMacroSnapshot`
  - Fetches: `/api/forex/macro`
  - Purpose: Display TradingView-backed US/EU yield curves, crypto indices, and the legacy stock/forex TradingView index panel for the macro route.

- `SpyHeatmapWidget` + `useSpyHeatmap`
  - Fetches: `/api/spy-heatmap?date=...`
  - Purpose: S&P 500 constituent heatmap with selectable date ranges. The backend shares five-minute snapshots between both panels and falls back from Unusual Whales to TradingView when the original provider fails. Tiles and sector/industry summaries prefer the explicit selected-period `change_percent`, retaining close-based calculation for original-provider rows. Missing returns remain N/A and do not dilute aggregate performance. `HeatmapSourceNotice` labels the source and delayed quotes; `stale: true` shows the original snapshot retrieval time and a saved-data warning (backend limit: one hour). Fallback sectors/industries use TradingView's native taxonomy. Container-width observation starts after loading mounts the map and reconnects after range changes so tiles fit the card rather than overflowing at the initial fallback width.

- `SectorOverviewWidget` + `useSectorOverview`
  - Fetches: `/api/spy-heatmap/sectors?date=...`
  - Purpose: S&P 500 sector/subsector performance trends with selectable date ranges; each sector expands to its industry breakdown. Uses the same backend snapshot/fallback and `HeatmapSourceNotice` metadata as the market heatmap, including an explicit warning when serving saved data. Sector labels follow the snapshot's provider taxonomy.

- `SectorRotationWidget` + `useSectorRotation` (`/stocks`)
  - Fetches: `/api/sector-rotation?timeframe=daily|weekly`
  - Purpose: Relative Rotation Graph — each of the 11 SPDR sector ETFs' JdK RS-Ratio/RS-Momentum trail vs. SPY, plotted as a quadrant scatter (leading/weakening/lagging/improving) with a legend that toggles sectors, a quadrant summary, and a table-view twin for the same data without hovering.

- `EarningsCalendarWidget` + `useEarningsCalendar` (`/stocks`)
  - Fetches: `/api/earnings/calendar?days=7`.
  - Purpose: horizontally-scrollable strip of the next 7 days, with market-cap-ranked tickers, release-session emoji, and EPS estimates/actuals in the reporting currency. Polls every 15 minutes. Backend snapshots fall back from blocked/unavailable Nasdaq to TradingView's US earnings scanner. Shared `EarningsSourceNotice` labels `source`/`sources`, warns about `failed_dates`/`stale_dates`, and dates that failed show "Data unavailable for this date" rather than "No major earnings". Overflow labels use the true daily count even when the API trims rows. Calendar dates use the provider's UTC date; source estimates/dates may change.
  - Portfolio awareness: accepts `portfolioLookup` (passed from `App.tsx`, same source as the tweet-card Held/Recently Held badges) and renders a `PortfolioTickerBadge` next to any reporting ticker currently or recently held — so an upcoming earnings date on one of your own positions stands out from the rest of the calendar.
  - `EarningsResultsWidget` / `useEarningsResults` uses `/api/earnings/results?days=5` and the same per-date snapshots, 15-minute polling and source/availability notice. Actual EPS and consensus belong to the matched report date; a future report never displays the previous quarter's actual EPS. Results show reporting currencies and preserve beat/miss filters; an incomplete empty window says results are unavailable rather than asserting nobody reported. `as_of` identifies the oldest included snapshot's original retrieval time; saved snapshots expire after 24 hours.

- `PortfolioPanel` + `usePortfolio`
  - Fetches: `/api/portfolio/positions` and `/api/portfolio/summary`
  - Mutates: `POST /api/portfolio/positions`, `PATCH /api/portfolio/positions/{position_id}`, `DELETE /api/portfolio/positions/{position_id}`
  - Purpose: manage IBKR stock positions and monitor live unrealized PnL.

- `PortfolioValueChart` + `usePortfolioHistory`
  - Fetches: `/api/portfolio/history?range=...` (polls every 5m; holds the previous render at reduced opacity while a new range loads)
  - Purpose: show portfolio value over time against cost basis, labelling each point as a recorded snapshot, a price reconstruction, or the live quote.

- `PortfolioAssetInsights` + `usePortfolioInsights`
  - Fetches: `/api/portfolio/insights` (polls every 5m)
  - Purpose: surface which holdings are at, near, or recently at an all-time high/low, plus their 52-week range position and weight.

- `PortfolioDiversification` + `usePortfolioInsights`
  - Fetches: `/api/portfolio/insights` (same hook/poll as `PortfolioAssetInsights`, no extra request)
  - Purpose: group holdings into sectors (equities/ETFs via GICS sector, other asset kinds via category) and show a balance label plus largest holding/sector, backed by a Herfindahl-Hirschman concentration score at both the holding and sector level.

## Not Yet Mounted

- No known unmounted widgets in `frontend/src/components/` for currently exposed market endpoints.

## Reuse Guidance

- Prefer adding new widgets as isolated components with a dedicated hook per endpoint.
- Keep endpoint contracts mirrored in `frontend/src/types.ts`.
- For any new endpoint connection, add:
  - one component-level test (render/data states),
  - one integration-style test in `App.test.tsx` if mounted in `App`.


## Local Windows ChatGPT integration (2026-11-04)

The account-change action stays available during a pending sign-in and replaces that attempt. **Cancel sign-in** also lets the owner stop a waiting OAuth flow.

Local follow-up (2026-11-05): ChatGPTAdvisor offers **Use a different account**, regular browser OAuth navigation and a saved-account selector. It keeps inference disabled during pending sign-in. The existing Forex and stock/futures mention views receive canonical symbols from the shared parser, including plain currency pairs and explicit futures suffixes; sentiment attribution recognizes their original written aliases.

The local installation adds GET `/api/advisor/chatgpt/status`, POST `/api/advisor/chatgpt/login`, and POST `/api/advisor/chatgpt/check`. AdvisorPanel includes Continue with ChatGPT and a manual Run market check action. The check reuses existing market/holdings/candidate/ticker data collectors, validates a complete structured response before journal writes, and records the completed cursor. It uses separately authorized ChatGPT plan usage with encrypted local tokens and no API-key billing fallback. Writes are restricted to the local dashboard origin. The production frontend and API run together through `app.windows_server` on port 8791. See `README_WINDOWS.md` for launchers, provider credentials, and test limitations.
