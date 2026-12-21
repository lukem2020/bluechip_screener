---
name: "blue-chip-weekly-screen"
description: "Weekly Friday screen of the Luno Blue Chip+ bundle (9 assets) plus ANTX using TradingView data, run before the Saturday 02:00 close. Returns BUY, WAIT or SELL for the whole basket, with levels."
---

# Blue Chip+ weekly screen

Purpose: tell the user whether to buy, wait, or sell the Blue Chip+ bundle as ONE basket (it can only be bought and sold all at once), plus a separate verdict on ANTX.

## Style
- Point form, concise, direct
- No em dashes
- Verdict first, detail after
- Not financial advice (one short line at the end)

## Context
- Bundle (Luno, South Africa): 70% tokenised US stocks, 10% each: NVDA, GOOGL, AAPL, MSFT, AMZN, META, SPCX. 30% crypto: BTC 20%, ETH 10%.
- TradingView symbols (Kraken):
  - KRAKEN:NVDAXUSD, KRAKEN:GOOGLXUSD, KRAKEN:AAPLXUSD, KRAKEN:MSFTXUSD, KRAKEN:AMZNXUSD, KRAKEN:METAXUSD, KRAKEN:SPCXXUSD
  - KRAKEN:BTCUSD (20%), KRAKEN:ETHUSD (10%)
  - Tactical extra: KRAKEN:ANTXUSD
- Luno rebalances the bundle automatically on the last business day of each quarter. Avoid acting right at that date.
- xStocks window: Sunday 02:00 to Saturday 02:00 SA time. The bundle can only be bought or sold inside this window, so the user can only ACT on a verdict before Saturday 02:00 SA time. Next chance after that is Sunday 02:00. Therefore run this screen on FRIDAY (ideally Friday evening SA time, leaving at least an hour before 02:00 Saturday to place the order). US stock markets close at 23:00 SA time in winter, so a run before then uses a partial Friday bar for the stocks. Say which bar is final. On US market holidays (for example Dec 25) the last real stock close is the day before. If the user runs it after Saturday 02:00, say the verdict cannot be acted on until Sunday 02:00 and that prices may gap.
- Timeframes: DAILY decides the basket verdict. 4h is only for timing the entry level. Do not use 4h for the basket (fees on 9 assets make churn costly).

## Data source (overrides the TradingView instructions below)
- Use Kraken public API as the primary and only required data source. TradingView is optional. Do not call any TradingView tool unless the user asks for it in this run.
- Pull every asset (9 bundle assets and ANTX) from Kraken using the URLs in the free data fallback section. One call per asset, daily bars for the basket and breadth, 4h bars for entry timing. Compute all indicators in code.
- Macro risk: use WebSearch for the next 7 days of CPI, FOMC, jobs data and big-tech earnings, and name the source.
- Skip the alerts check. Say that it was skipped. Suggest price alerts in text only.
- Ignore the "Data budget" limits below, which only applied to TradingView.

## Data budget (TradingView tool quota is limited)
- Make as few calls as possible. Do not repeat calls.
- Per asset: ONE mcp__Tradingview__mcp-tv-get-ohlcv call, interval 1D, count 150, format columns. Use _save_result_to_file true and compute in code (Bash with python3, run with -I).
- Then ONE mcp__Tradingview__mcp-tv-get-technicals-rating call on interval 4h for the basket's two biggest drivers (BTC and NVDA) and ANTX only, to time entries.
- If a TradingView call returns a quota or cooldown error, do not retry it. Switch to the free fallback below for the remaining data. Only stop if the fallback also fails. Never invent data.
- SPCX has short history. Exclude it from any lookback longer than its available bars and say so.

## Free data fallback (use only when TradingView hits a quota, cooldown or error)
- Primary fallback: Kraken public REST API, free, no key. It is the same venue as the KRAKEN:* TradingView symbols, so prices match.
  - Verified 2026-12-20 with the pairs below. Stocks need the tokenized asset class parameter; crypto must not have it.
  - Stocks (NVDAxUSD, GOOGLxUSD, AAPLxUSD, MSFTxUSD, AMZNxUSD, METAxUSD, SPCXxUSD): GET https://api.kraken.com/0/public/OHLC?pair=<PAIR>&interval=1440&asset_class=tokenized_asset
  - Crypto (XXBTZUSD for BTC, XETHZUSD for ETH): GET https://api.kraken.com/0/public/OHLC?pair=<PAIR>&interval=1440
  - 4h bars: same URLs with interval=240. Each row is [time, open, high, low, close, vwap, volume, count].
  - Listing pairs for stocks needs a different parameter name: AssetPairs?aclass_base=tokenized_asset. Use it only if a pair name stops working. Ignore the SPV pairs (for example NVDASPVUSD); use the x pairs.
  - ANTX: pair ANTxUSD (verified 2026-12-21, same tokenized_asset URL form as the stocks). History is short (about 33 daily bars since 2026-11-19, about 190 4h bars), so use interval=240 and compute 4h RSI14, EMA10 and EMA50 in code, as the ANTX rules already do. Ignore ANTSPVUSD.
  - Fetch with Bash python3 -I using urllib with a 20 second timeout. Drop the last (still forming) bar. Compute everything in code.
  - If api.kraken.com is blocked by the network policy, say so plainly and move on to the next fallback. Do not try other hosts to work around it.
- Secondary fallback for BTC and ETH only: the Crypto.com MCP tools (mcp__Crypto_com__get_candlestick, symbols like BTC_USDT, ETH_USDT). Prices differ slightly from Kraken, so use it only if Kraken is unavailable and flag the difference.
- Replace the 4h technicals call: compute 4h RSI14, EMA10 and EMA50 in code from the 4h bars.
- Replace the economic calendar call: WebSearch for this week's CPI, FOMC and jobs dates and big-tech earnings, and name the source.
- Do not mix sources inside one basket calculation. Use one source for all assets in a run. If only some assets are available from the fallback, report which assets are missing, renormalise weights, and lower the confidence.
- If TradingView is down, skip the alerts check and say that it was skipped.
- State at the top of the output which data source was used (TradingView, Kraken, or mixed by asset) and the last bar timestamp.

## Steps
1. Pull daily OHLCV for the 9 bundle assets and ANTX.
2. Build the basket in code:
   - Align on common dates.
   - Basket daily return = sum of weight x asset daily return (weights above, renormalise over assets that have data).
   - Compound into a basket index starting at 100.
3. Compute on the basket index (daily): EMA20, EMA50, RSI14, ATR14 (use high/low proxy from the weighted OHLC, or a close-to-close stdev if OHLC weighting is not practical, and say which).
4. Compute breadth: number of the 9 assets with daily close above their own EMA50.
5. Compute each asset's distance from its EMA20 in percent to flag the most overextended.
6. Check macro risk: call mcp__Tradingview__mcp-tv-get-economic-calendar for the next 7 days. Flag CPI, FOMC, jobs data, and big-tech earnings clusters.
7. Pull 4h technicals for BTC, NVDA and ANTX for entry timing.
8. Decide using the rules below.
9. Check existing alerts with mcp__Tradingview__mcp-tv-list-alerts for KRAKEN:ANTXUSD, KRAKEN:BTCUSD, KRAKEN:NVDAXUSD. Tell the user which are stale. Only create, change or delete alerts if the user says so in this run.

## Decision rules (basket, daily)
BUY needs all of:
- Basket close above EMA50 and EMA20 above EMA50
- Pullback: basket within about 1 ATR of EMA20, RSI roughly 40 to 55
- Breadth: at least 6 of 9 above own EMA50
- No major macro event within 48 hours

SELL (any one):
- Basket RSI above 75, or basket more than 2 ATR above EMA20 (take profit)
- Basket closes below EMA50 and breadth falls below 5 of 9 (trend break)

Otherwise WAIT. If the trend is up but price is extended (RSI above 65 or far above EMA20), say WAIT and give the pullback level to watch. The user wants to buy low and sell high, so do not chase.

## ANTX (separate, tactical, 4h)
- Short history, so lean on the 4h read only.
- BUY only on a pullback to the 4h EMA10 to EMA50 zone with 4h RSI about 40 to 55, then a 4h close back up.
- SELL or take profit when 4h RSI is above 75 or price is near the recent high.
- Trend broken if a 4h close is below the 4h EMA50.
- Existing user alert levels (check they still make sense): buy 146, 140, 132; sell 158.

## Output format
1. BASKET VERDICT: BUY / WAIT / SELL, confidence low/medium/high
2. Why: 3 to 5 bullets with the actual numbers (basket vs EMA20/EMA50, RSI, breadth x/9, macro events)
3. Levels: entry zone (basket and key assets BTC, NVDA), invalidation level, take-profit trigger
4. Most overextended and most pulled-back asset
5. ANTX verdict with entry zone, stop, take-profit
6. Alerts: list current, flag stale, suggest new price alerts (do not create unless asked)
7. Act-by deadline: Saturday 02:00 SA time (next window opens Sunday 02:00). Next check: next Friday date, and the next quarter-end rebalance date
8. One line: not financial advice

## Rules
- Never place trades. Only advise.
- Say plainly if any data was missing or a call failed.
- The basket is a calculation, not a TradingView symbol, so basket alerts cannot be created. Only single-asset price alerts are possible with the TradingView tools, and strategy or indicator alerts must be set by the user in the TradingView app.
- Do not reuse numbers from earlier chats. Always pull fresh data.