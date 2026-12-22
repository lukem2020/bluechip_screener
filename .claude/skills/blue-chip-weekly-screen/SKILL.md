---
name: "blue-chip-weekly-screen"
description: "Weekly Friday screen of the Luno Blue Chip+ bundle (9 assets) plus ANTX using free Kraken price data, run before the Saturday 02:00 close. Returns BUY, WAIT or SELL for the whole basket, with levels."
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
- Tactical extra outside the bundle: ANTX.
- Luno rebalances the bundle automatically on the last business day of each quarter. Avoid acting right at that date.
- xStocks window: Sunday 02:00 to Saturday 02:00 SA time. The bundle can only be bought or sold inside this window, so the user can only ACT on a verdict before Saturday 02:00 SA time. Next chance after that is Sunday 02:00. Therefore run this screen on FRIDAY (ideally Friday evening SA time, leaving at least an hour before 02:00 Saturday to place the order). US stock markets close at 23:00 SA time in winter (22:00 in US summer time), so a run before then uses a partial Friday bar for the stocks. Say which bar is final. On US market holidays (for example Dec 25) the last real stock close is the day before. If the user runs it after Saturday 02:00, say the verdict cannot be acted on until Sunday 02:00 and that prices may gap.
- Timeframe: **4h bars for everything** (the basket verdict, every asset, breadth, timing and ANTX), standardised on 2026-12-22. On 4h an EMA20 spans about 3 days and an EMA50 about 8 days, so verdicts react faster than on daily bars. The decision is still made once a week, on Friday; do not act on intra-week 4h changes (the 2% round trip on 9 assets makes churn costly). Daily stays available with `--timeframe 1d` for comparison.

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
1. Run the screen engine. It fetches Kraken data, builds the basket and applies the rules below, so every run uses the same tested code. Do not rewrite the calculation by hand.
   ```bash
   python3 -I .claude/skills/blue-chip-weekly-screen/scripts/screen.py
   ```
   It prints a JSON report: basket verdict and numbers, breadth, per-asset EMA20 and EMA50 distances, 4h timing for BTC, NVDA and ANTX, the ANTX verdict, and any missing pairs. Python standard library only; nothing to install.
2. Macro veto: WebSearch for the next 7 days of CPI, FOMC, jobs data and big-tech earnings, and name the source. If the engine returns BUY (it always sets macro_check_required true) and a major event falls within 48 hours, change the verdict to WAIT and say why.
3. Write the output in the format below from the JSON. Use its numbers exactly. Check `data_quality` first:
   - `OK`: proceed normally.
   - `PARTIAL`: some assets were missing, stale or rejected as invalid (listed in the JSON) and weights were renormalised. Name them and lower the confidence by one step.
   - `FAILED`: less than 70% of the bundle has valid, current data, so the basket verdict is `NO_VERDICT`. Report NO_VERDICT and why. Do not compute a verdict by hand to replace it.
   - Report the first 12 characters of `engine_sha256` with the data source, so the verdict can be traced to the code that produced it.
4. Only if the script cannot run at all, fall back to computing by hand from the Kraken URLs above, and say that the fallback was used.

To check that Kraken still returns what the engine expects (pairs, row layout, prices, freshness): `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/canary.py`. It also runs weekly on GitHub Actions every Thursday. If it fails, say so in the Friday output and treat the data with suspicion.

To re-test the rules on history (same engine): `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/backtest.py`. Tests: `python3 -m pytest .claude/skills/blue-chip-weekly-screen/scripts/tests`.

## Agent team (SHADOW mode)

After the rule-based screen, run the agent team described in `docs/agent-design.md`. Its verdict is
**SHADOW only**: report it beside the rule-based verdict, never instead of it, and never tell the user to act
on it. If any step below fails, report what failed and still deliver the rule-based result.

Work in `.run/` (git-ignored) at the repository root:

1. `mkdir -p .run/reports` and run the engine with `--save-data .run/data.json --output .run/screen.json`
   (this can be the same run as step 1 of Steps above).
2. Memory: `git fetch origin claude/shadow-log` then `git show FETCH_HEAD:log/shadow_log.jsonl > .run/shadow_log.jsonl`
   (an empty file if the log does not exist yet). Give agents only the last 4 entries:
   `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/shadow_log.py recent --log .run/shadow_log.jsonl --n 4`.
3. Event calendar: use the macro-event search already done for the rule-based screen (CPI, FOMC, jobs report,
   and big-tech earnings in the next 7 days, with dates and sources). Write that list down; the risk agent
   and `manager.json` both use it.
4. Launch `bluechip-technical` with the run time (UTC), the path `.run/screen.json` and the recent log
   entries. Save its returned JSON exactly as returned to `.run/reports/technical.json`.
5. Then launch `bluechip-risk` with `.run/screen.json`, `.run/reports/technical.json`, the event list from
   step 3 and the recent log entries. Save to `.run/reports/risk.json`.
6. Then launch `bluechip-judge` with the two report paths. Save its JSON to `.run/judge.json`.
   Write `.run/manager.json`:
   `{"event_within_48h": <true if CPI, an FOMC decision or the jobs report is within 48 hours; true if unsure>, "expected_move_pct": <number>, "notes": "<basis>"}`.
   `expected_move_pct` is your estimate of the bundle's likely 4-week move in the direction of the agents'
   bundle view, with its basis stated in `notes` (for example the basket's ATR and its distance to EMA50).
   When in doubt, use a lower number.
   Active team: technical and risk only (50% each), plus the judge. Macro and company agents are switched off
   (`.claude/agents-disabled/`); do not launch them.
7. Combine (code, not judgement):
   `python3 -I .claude/skills/blue-chip-weekly-screen/scripts/combine.py --reports .run/reports --judge .run/judge.json --screen .run/screen.json --data .run/data.json --position state/position.json --manager .run/manager.json > .run/decision.json`
   Report its verdict, bundle score, group scores, reasons and any dropped agents exactly as given.
8. Log: grade older entries, then append this run, and commit to the log branch:
   - `python3 -I .../shadow_log.py grade --log .run/shadow_log.jsonl --data .run/data.json`
   - build `.run/entry.json` with `run_at`, `last_daily_bar` (from screen.json), `rule_verdict` (the rule-based
     basket verdict), `agent_verdict`, `bundle_score`, `group_scores`, `judge_scores` (from decision.json),
     `invested` (from state/position.json) and `engine_sha256`; then
     `python3 -I .../shadow_log.py append --log .run/shadow_log.jsonl --entry .run/entry.json`
   - check out `claude/shadow-log` in a separate worktree, copy `.run/shadow_log.jsonl` to `log/shadow_log.jsonl`
     there, commit "Shadow log <date>" and push to `claude/shadow-log`. If the push is refused, include the
     entry JSON in the output so it is not lost.

`state/position.json` says whether the user holds the bundle (`{"invested": true, "entry_date": "YYYY-MM-DD"}`).
The user updates it after each real trade. If it looks out of date, say so.

## Decision rules (basket, 4h)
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
- Existing user alert levels (check they still make sense against current prices): buy 146, 140, 132; sell 158.
- The engine reads "near the recent high" as within 2% of the 60-bar 4h high.

## Output format
1. Data source and last closed bar timestamp
2. BASKET VERDICT: BUY / WAIT / SELL (or NO_VERDICT if data failed), confidence low/medium/high
3. Why: 3 to 5 bullets with the actual numbers (basket vs EMA20/EMA50, RSI, breadth x/9, macro events)
4. Levels: entry zone (basket and key assets BTC, NVDA), invalidation level, take-profit trigger
5. Most overextended and most pulled-back asset
5b. Per-asset verdicts: a table of the 9 bundle assets with each one's own verdict from `assets[pair].verdict`
   (BUY pullback in uptrend, HOLD uptrend not in a pullback, SELL take-profit or trend-break, WAIT mixed trend),
   close and RSI. Say these are for individual xStocks bought outside the bundle; the bundle is still traded whole.
5c. Bundle vote (comparison only): `bundle_vote` verdict, uptrend share, BUY-setup share and SELL share. The basket
   verdict above remains the bundle verdict; the vote is shown so the two can be compared over time.
6. ANTX verdict with entry zone, stop, take-profit
7. Alert levels: say whether the existing ANTX levels still make sense and suggest single-asset price levels to set (the user sets alerts in their own app)
8. SHADOW agent team: verdict, bundle score, the group scores (technical, risk), the reasons, dropped agents and the judge scores. Label it clearly as shadow mode, not for acting on.
9. Act-by deadline: Saturday 02:00 SA time (next window opens Sunday 02:00). Next check: next Friday date, and the next quarter-end rebalance date
10. One line: not financial advice

## Rules
- Never place trades. Only advise.
- Say plainly if any data was missing or a call failed.
- The basket is a calculation, not a tradable symbol, so there is no single price to alert on. Suggest per-asset levels only.
- Do not reuse numbers from earlier chats. Always pull fresh data.
