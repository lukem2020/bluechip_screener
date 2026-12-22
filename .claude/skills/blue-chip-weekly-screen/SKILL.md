---
name: "blue-chip-weekly-screen"
description: "Weekly Friday per-stock screen of the Luno Blue Chip+ assets (NVDA, GOOGL, AAPL, MSFT, AMZN, META, SPCX, BTC, ETH) plus ANTX, on free Kraken 4h data, run before the Saturday 02:00 close. Rates each asset with TradingView-style technical ratings and gives each its own BUY, SELL or NEUTRAL, with pivot levels."
---

# Blue Chip+ weekly per-stock screen

Purpose: tell the user, for each of 10 assets on its own, whether the technicals say BUY, SELL or NEUTRAL this
week. The assets are judged and traded individually, not as one basket.

## Style
- Point form, concise, direct
- No em dashes
- Signals first, detail after
- Not financial advice (one short line at the end)

## Context
- Assets: NVDA, GOOGL, AAPL, MSFT, AMZN, META, SPCX (tokenised US stocks), BTC, ETH (crypto), and ANTX.
  They are the Luno Blue Chip+ constituents plus ANTX, rated one by one; the bundle weights no longer matter.
- Fees: assumed 1% per buy or sell, so every buy then sell costs about 2%. The user has not yet confirmed
  Luno's fee for single xStocks; say it is an assumption.
- xStocks window: Sunday 02:00 to Saturday 02:00 SA time. The user can only act before Saturday 02:00 SA
  time; the next chance is Sunday 02:00. Run on FRIDAY evening SA time, leaving at least an hour before
  02:00. US stock markets close at 23:00 SA time in winter (22:00 in US summer time); the screen uses closed
  4h bars only, so say which bar is the last one used. On US market holidays (for example Dec 25) stock bars
  barely move. If run after Saturday 02:00, say nothing can be acted on until Sunday 02:00 and prices may gap.
- Timeframe: 4h bars for every asset (daily available with `--timeframe 1d` for comparison). The decision is
  made once a week, on Friday; do not act on intra-week changes.
- Code: `kraken_data.py` (fetch and checks), `ratings.py` (TradingView-style ratings), `stocks.py` (per-stock
  screen), `combine.py` (agent scoring), `shadow_log.py` (grading), `backtest.py`, `canary.py`.

## Data source: Kraken public API (free, no key)
- Verified 2026-12-21. Stocks and ANTX need the tokenized asset class parameter; crypto must not have it.
- Pairs:
  - Stocks: NVDAxUSD, GOOGLxUSD, AAPLxUSD, MSFTxUSD, AMZNxUSD, METAxUSD, SPCXxUSD
  - Crypto: XXBTZUSD (BTC), XETHZUSD (ETH)
  - ANTX: ANTxUSD
  - Ignore the SPV pairs (for example NVDASPVUSD, ANTSPVUSD); use the x pairs.
- 4h bars (the default):
  - Stocks and ANTX: GET https://api.kraken.com/0/public/OHLC?pair=<PAIR>&interval=240&asset_class=tokenized_asset
  - Crypto: GET https://api.kraken.com/0/public/OHLC?pair=<PAIR>&interval=240
- Daily bars (comparison only): same URLs with interval=1440. Kraken serves about 720 bars, so 4h history is about 120 days.
- Each row is [time, open, high, low, close, vwap, volume, count]. Time is the bar open in unix seconds, UTC.
- Live quotes (optional, for the current price): GET https://api.kraken.com/0/public/Ticker?pair=<PAIRS> with the same asset_class rule. Comma-separate pairs of the same class.
- If a pair name stops working, list pairs with GET https://api.kraken.com/0/public/AssetPairs?aclass_base=tokenized_asset (note the different parameter name).
- Fetch with Bash python3 -I using urllib with a 20 second timeout. Drop the last (still forming) bar. Compute every indicator in code.
- Tokenised stocks trade on Kraken outside US hours, so a bar can include weekend or overnight trading, and many weekend 4h stock bars barely move. Treat it as Kraken's price, not the US close, and say so.
- Every pair has well over the 60 4h bars the engine needs. On daily bars SPCX (about 190) and ANTX (about 33, since 2026-11-19) are short; say so if daily is used.
- If api.kraken.com is blocked by the network policy, say so plainly and stop. Do not try other hosts to work around it.
- Backup for BTC and ETH only, if Kraken fails for crypto: the Crypto.com MCP tools (mcp__Crypto_com__get_candlestick, symbols BTC_USDT, ETH_USDT). Prices differ slightly from Kraken, so flag it and lower the confidence.
- Never invent data. If some assets are missing, report which ones, renormalise weights, and lower the confidence.
- State at the top of the output the data source and the last closed bar timestamp.

## Steps
1. Run the per-stock screen (tested code; do not recompute anything by hand):
   ```bash
   mkdir -p .run/reports
   python3 -I .claude/skills/blue-chip-weekly-screen/scripts/stocks.py --save-data .run/data.json --output .run/stocks.json
   ```
   For each asset it returns the rule `signal` (BUY / SELL / NEUTRAL, or UNAVAILABLE with a reason), the Summary,
   Oscillators and Moving Averages ratings with their sell / neutral / buy counts, every indicator with its value
   and vote, the price, and weekly pivots. Python standard library only; nothing to install.
2. Check `data_quality`: OK, PARTIAL (name the UNAVAILABLE assets and why) or FAILED (report that no asset could
   be rated and stop the per-stock part). Report the first 12 characters of `engine_sha256`.
3. Run the agent team in SHADOW mode (below).
4. Write the output in the format below, using the JSON numbers exactly.

To re-test the rule on history (same code): `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/backtest.py`
(per-stock by default). Kraken health check: `scripts/canary.py` (also runs weekly on GitHub Actions every
Thursday; if it failed, say so). Tests: `python3 -m pytest .claude/skills/blue-chip-weekly-screen/scripts/tests`.

## Signal rule (per asset)
- Ratings follow TradingView's Technicals method: 11 oscillators and 15 moving averages each vote Buy, Neutral
  or Sell; each group's rating is the average vote; the Summary is the average of the two groups, mapped to
  Strong sell / Sell / Neutral / Buy / Strong buy. Verified against a real GOOGLX 4h TradingView screenshot.
- **BUY** on a Summary of Buy or Strong buy. **SELL** on Sell or Strong sell (meaning: sell if held, do not buy).
  **NEUTRAL** otherwise.
- Closed bars only, so the result is repeatable; TradingView's live gauges also count the forming bar and can
  differ slightly.
- There are no risk overrides (no stop rule, no event block); the user chose ratings, the Technical agent and
  the Judge only.

## Agent team (SHADOW mode)

Active: the Technical agent and the Judge. Their verdicts are SHADOW only: report them beside the rule signals,
never instead of them, and never tell the user to act on them. If a step fails, say what failed and still
deliver the rule signals. Launch no other agents.

1. Memory: `git fetch origin claude/shadow-log` then `git show FETCH_HEAD:log/shadow_log.jsonl > .run/shadow_log.jsonl`
   (an empty file if missing); recent entries:
   `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/shadow_log.py recent --log .run/shadow_log.jsonl --n 4`.
2. Launch `bluechip-technical` with the run time (UTC), the path `.run/stocks.json` and the recent entries.
   Save its returned JSON exactly as returned to `.run/reports/technical.json`.
3. Launch `bluechip-judge` with `.run/reports/technical.json` and `.run/stocks.json`. Save to `.run/judge.json`.
4. Combine (code): `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/combine.py --report .run/reports/technical.json --judge .run/judge.json --stocks .run/stocks.json > .run/decision.json`.
   Per asset: agent score = direction x confidence x judge score / 100; BUY at +35 or more with
   has_opportunity yes, SELL at -35 or less, else NEUTRAL.
5. Log: grade older entries, append this run, commit to the log branch:
   - `python3 -I .../shadow_log.py grade --log .run/shadow_log.jsonl --data .run/data.json`
   - build `.run/entry.json`: `{"run_at": ..., "last_bar": <the newest asset last bar as unix seconds>,
     "timeframe": "4h", "engine_sha256": ..., "assets": {"NVDA": {"rule": <rule signal>, "agent": <agent verdict>}, ...}}`
     for all 10 assets, then `python3 -I .../shadow_log.py append --log .run/shadow_log.jsonl --entry .run/entry.json`
   - check out `claude/shadow-log` in a separate worktree, copy `.run/shadow_log.jsonl` to `log/shadow_log.jsonl`,
     commit "Shadow log <date>" and push to `claude/shadow-log`. If the push is refused, include the entry JSON
     in the output so it is not lost.

## Output format
1. Data source, timeframe (4h), last closed bar used, data quality, engine fingerprint (12 characters)
2. **Signals:** BUY list, SELL list, NEUTRAL list (one line each), then any UNAVAILABLE with the reason
3. Table, one row per asset: Asset | Signal | Summary (sell/neutral/buy) | Oscillators | Moving Averages |
   Price | Weekly pivots S1 / P / R1 (classic) | SHADOW agent verdict and score
4. Notes for each BUY and SELL: one line each on what drives it (for example "MAs Strong buy 14/15, oscillators
   neutral, RSI 64, under R1 at 295"), taken from the indicators
5. SHADOW agent team: judge score, where the agent disagrees with the rule and why (not for acting on)
6. Fees: every buy then sell costs about 2% (1% per side, assumed until confirmed)
7. Act-by: Saturday 02:00 SA time (next window opens Sunday 02:00). Next check: next Friday's date
8. One line: not financial advice

Finish with a phone summary of at most five lines: the BUY assets, the SELL assets, the strongest signal, any
data problem, and the act-by deadline.

## Rules
- Never place trades. Only advise.
- Say plainly if any data was missing or a step failed.
- Do not reuse numbers from earlier chats. Always pull fresh data.
