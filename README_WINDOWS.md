# Fintwit Web: local Windows installation

Start with **Start_APP.bat**. It opens http://127.0.0.1:8791 and keeps a launcher console open. Close using Ctrl+C in that console or **Stop_APP.bat**. No Docker is required. The Python environment and built dashboard are installed in this project.

## ChatGPT Plus / Pro

Run **Continue_with_ChatGPT.bat**, sign in through OpenAI's browser page, approve this application's plan access, and select a model returned by your account. Alternatively open **Advisor**, use **Continue with ChatGPT**, save a watchlist/strategy, and click **Run market check**. The browser flow selects an available plan model automatically; the BAT sign-in offers a model choice.

**ChatGPT_status.bat** displays connection status. **Test_ChatGPT.bat** sends one small real request after authorization. `ChatGPT_status.bat logout` revokes this application's connection. You can also manage access and allowance in ChatGPT Settings > Usage.

The implementation follows the documented Sign in with ChatGPT flow and the TradingAgents change linked by the user. It does not read another app's credentials or fall back to API-key billing. Windows DPAPI encrypts this app's tokens in `.local/chatgpt-auth.json`. Avoid deleting `.local` unless you intend to discard your sign-in and runtime state.

Checks are manual. Each app permits six inference requests per rolling hour by default; adjust `CHATGPT_MAX_CALLS_PER_HOUR` in `.env`. Both apps still share the account's applicable ChatGPT plan limits. These settings do not grant extra allowance.

Each local check gathers market context, holdings, recent journal entries and ticker leads, then inspects up to eight tickers, prioritizing existing holdings and watchlist entries. Paper-strategy rules and positions are included. Source errors remain explicit evidence gaps. This bounded in-app workflow replaces the external Claude routine; it does not install a scheduled cloud agent.

## Accounts and keys

To change ChatGPT identities, use **Use a different account** in Advisor or run **Switch_ChatGPT_account.bat**. Following the local FinRobot implementation, it starts a fresh dynamic-client registration in your normal browser without the saved client ID, email hint or ID-token hint. Choose the desired account on OpenAI's page. The current connection stays active until the new identity and plan permission have been validated. Verified registrations are encrypted separately within the same local credential file; the Advisor account selector lets you return to a saved account.

Symbol recognition supports common Forex pairs as `EUR/USD`, `EURUSD`, `$EURUSD`, `#EURUSD`, `EUR-USD`, and `EURUSD=X`. Supported explicit futures aliases include `ES_F`, `NQ_F`, `YM_F`, index micros, oil, natural gas, metals and Treasury futures, with `$`, `#`, or no prefix. Existing ES/NQ/YM identifiers are preserved; other futures use `=F` to distinguish instruments such as crude oil `CL=F` from Colgate stock `CL`. Price availability depends on the data provider; missing spot-metal quotes stay unavailable.

| Feature | Required setup |
|---|---|
| ChatGPT Advisor | Plus/Pro sign-in and permission for this app; no OpenAI API key |
| Public market/news pages | No additional key for the configured public providers; availability/rate limits vary |
| X Following timeline | `X_AUTH_TOKEN` and `X_CT0` session cookies in `.env`; these are sensitive account credentials |
| Reddit posts and trends | Arctic Shift public archive; no Reddit account, API key or payment required |
| Signa | Optional `SIGNA_KEY`; its features stay unavailable without it |
| IBKR | Optional broker configuration; disabled in this installation |
| Hugging Face downloads | Public models do not require a token; an optional HF token can improve rate limits |

This installation binds only to the local PC. New inference actions require local access and reject unrelated website origins. Recommendations are appended to the existing journal; no brokerage orders are placed.

## Files and maintenance

Server logs: `logs/windows-server.log`. Data: `data.db`. Models: `models/` and `.cache/`. The first startup downloads public analysis models and can take several minutes. Later starts reuse the files. A feed being blocked or unconfigured is not evidence of zero sentiment.

Local additions: `app/chatgpt_plan/`, `app/services/chatgpt_advisor.py`, Advisor UI controls, `app/windows_server.py`, and launchers. Back up the database and local additions before updating upstream. `requirements.txt` includes the local ChatGPT client dependencies; the Python environment and frontend dependencies are isolated here.

The ported authentication code/tests retain the Apache-2.0 license and attribution in `app/chatgpt_plan/`.

## Reddit archive collection

`REDDIT_SOURCE=arctic_shift` is the default. The worker collects public submissions from the six configured finance communities every 15 minutes, analyzes titles/bodies locally, and stores trend reports in SQLite. The Posts tab shows newest archived submissions, rather than Reddit's hot ranking. Comments are not collected or analyzed. Removed/deleted and pinned submissions are excluded. Scores/comment totals are archive snapshots and can remain incomplete for roughly 36 hours, so rankings use observed mentions and unique authors instead of engagement.

The notice above both Reddit tabs checks source health every 30 seconds. It highlights request failures, partial collection, caches over 30 minutes old, stale trend reports, and communities without a usable post in six hours (which can mean quiet activity or archive delay). Expand it for last-success/newest-post timestamps, retry time and the service status link. Trends/posts refresh every minute in the browser. If a refresh fails, the last good results remain visible with a warning, including across server restarts. Browser/backend connectivity failures are also reported.

Collection is limited to ten 100-post pages per community per 48-hour window by default (`REDDIT_ARCHIVE_MAX_PAGES`, bounded 1–20), with serial requests at most twice per second, 25-second request timeouts, cached responses and rate-limit backoff. Partial comparisons withhold momentum/emerging labels. A third-party archive cannot guarantee full or immediate coverage or future uptime. The cache is `.local/reddit-archive-cache.json`; do not interpret an outage as zero sentiment. Set `REDDIT_SOURCE=reddit` only if you already have approved Reddit API access and want the previous client.

Source API documentation: https://github.com/ArthurHeitmann/arctic_shift/blob/master/api/README.md

The first local analysis can take several minutes on a CPU. The notice shows batch progress; unchanged text is reused from `.local/reddit-analysis-cache.json` on later runs, including after restart. Edited text is analyzed again, while current scores/authors/comments are always attached from the latest collection. Cache entries expire after 30 days and are invalidated by analyzer package versions. Missing/unsupported sentiment models produce a visible worker failure instead of fabricated neutral sentiment. Model loading or analysis without progress for five minutes produces a warning.

References: https://developers.openai.com/siwc/token-sharing-open-source and https://github.com/TauricResearch/TradingAgents/commit/36479ae1fad3b786716713122d0e52ee0b47273f
