# Blue Chip+ agent team: design

Status: **approved with the defaults below and built (2026-12-21); running in SHADOW mode.** Updated 2026-12-22: the active team is **Technical and Risk only (50% each) plus the Judge**; Macro & Events and Company & News are switched off (files in `.claude/agents-disabled/`), the run's own calendar search supplies the event list, and "3 of 4 groups" becomes "both groups" (75% rounded up). Decisions taken: thresholds +35 / -35, 3 of 4 groups, 4% expected move; hard SELL at -15% from peak since entry; `state/position.json` kept by the user; shadow log on the `claude/shadow-log` branch; ANTX stays on the rule-based screen only.

> **Restructured 2026-12-22 (supersedes the bundle design below):** the screen no longer decides on the bundle.
> Each of 10 assets (NVDA, GOOGL, AAPL, MSFT, AMZN, META, SPCX, BTC, ETH, ANTX) is rated on its own with
> TradingView-style technical ratings on 4h bars (`scripts/ratings.py`, checked against a real TradingView
> GOOGLX screenshot) and gets its own signal: BUY on a Summary of Buy or Strong buy, SELL on Sell or Strong sell,
> otherwise NEUTRAL (`scripts/stocks.py`). The agent team is the **Technical agent and the Judge** only; their
> per-asset verdict (score = direction x confidence x judge / 100, BUY >= +35 with an opportunity, SELL <= -35)
> runs in SHADOW mode beside the rule signal (`scripts/combine.py`). The Risk agent and the hard risk rules are
> removed. The shadow log grades each asset after 4 weeks.
> **Cleanup 2026-12-22:** the bundle code (basket index, basket and vote rules, risk rules, position file) and the
> switched-off Macro, Company and Risk agents were deleted; git history keeps them. `screen.py` became
> `kraken_data.py`, the data layer only. Sections 3 to 9 below describe the earlier bundle design, for the record.

## 1. Goal and constraints

Decide each Friday whether to BUY, WAIT or SELL the Luno Blue Chip+ bundle, using a small team of AI agents
alongside the existing rule-based screen.

Hard constraints that shape every choice below:

- The bundle is bought and sold **whole** (NVDA, GOOGL, AAPL, MSFT, AMZN, META, SPCX at 10% each; BTC 20%; ETH 10%).
  Agents may assess each asset, but the decision is one call for the bundle.
- Luno charges **1% per buy or sell**, so every round trip costs **2%**.
- Trades happen only inside the xStocks window (Sunday 02:00 to Saturday 02:00 SA time); the run is Friday 23:20 SA.
- It runs as the existing scheduled task on the **Claude Pro plan**: no extra API keys or bills, and modest usage per run.
- Prices come from Kraken through the tested `screen.py`; agents never supply prices from memory.
- Per-asset verdicts and a comparison bundle vote (added 2026-12-22): each asset gets its own BUY / HOLD / SELL /
  WAIT on the basket's rules; the vote (60% uptrend and 30% in BUY setups to buy, 50% SELL to sell, provisional)
  is reported beside the basket verdict, which stays the bundle verdict.
- Timeframe (changed 2026-12-22): **4h bars for the basket, every asset and ANTX**; daily is available with
  `--timeframe 1d` for comparison. Decisions are still weekly, on Friday.
- Advice only. Nothing places trades.

## 2. What the evidence says (why the design is cautious)

- Most AI trading agents do not beat buy and hold in contamination-free tests (StockBench, arXiv 2510.02209).
- In a live real-money contest (Alpha Arena season 1), 4 of 6 models lost money; results were dominated by
  trading costs from overtrading.
- Backtests of AI agents are unreliable: models remember past prices, and reported Sharpe ratios fell 51 to 62%
  after their training cutoff. **This design can only be tested forward.**
- Risk control is the best-supported ingredient (FinCon ablations). Separating facts from opinion helps
  (arXiv 2410.12464). Short memory beats long memory. Debate between agents is unproven.
- Sources and details: see the research notes in the session that produced this document.

Design rules that follow: WAIT by default, trade rarely, risk can veto, numbers from code, facts labelled,
short memory, no debate rounds, and **shadow mode** before anything is acted on.

## 3. Architecture

```
Friday run (manager = the scheduled session, following the skill)
  1. screen.py                      -> numbers for every asset and the basket (existing, tested)
  2. four agents, in parallel, each in its own context:
       Technical  | Macro & Events | Company & News (x2 beliefs) | Risk
  3. judge                          -> scores each agent report 0-100, deductions only
  4. combine.py (code, not AI)      -> one bundle score from signals x confidence x judge score
  5. risk layer                     -> Risk agent veto + hard rules in code
  6. decision                       -> BUY / WAIT / SELL, fee hurdle, hysteresis
  7. shadow log                     -> record agent verdict beside the rule-based verdict
```

Agents are Claude Code agent files in `.claude/agents/`, adapted from TradingAgents (Apache-2.0) as noted below.

## 4. The agents

Each agent gets only the tools it needs and a step limit, so runs stay small. Every figure carries its source
and date; an inference is marked as one (rule kept from TradingAgents).

| Agent | Adapted from (TradingAgents) | Looks at | Tools | Steps |
|---|---|---|---|---|
| Technical | `quant` agent, `technical-analysis` skill | trend, momentum and volatility per asset and for the basket, read from `screen.py` JSON | Read the JSON only (no fetching) | 6 |
| Macro & Events | `macro` agent, `macro-outlook` skill | CPI, FOMC, jobs, rates, dollar, risk appetite; events in the next 7 days; crypto backdrop for the 30% crypto part | Web search and fetch | 10 |
| Company & News | `equity` agent, `company-snapshot` and `earnings-preview` skills | earnings dates, guidance, material news for the 7 stocks; major BTC/ETH news | Web search and fetch | 12 |
| Risk | `risk` agent, `risk-assessment` skill | drawdown, volatility, concentration (BTC is 20%), event risk; reads the other reports | Read only | 6 |

**Two beliefs, not debate** (idea from ContestTrade): the Company & News agent runs twice with different written
styles, *cautious* (weights confirmed facts, demands strong evidence) and *opportunistic* (weights catalysts and
momentum in news). Their outputs are averaged. This gives varied views without debate rounds.

**Facts and opinions** are reported separately: reported earnings, dates and figures are facts; analyst views,
sentiment and forecasts are opinions. When the basket trend is down, the manager weights facts over opinions.

**Memory**: each agent sees only the last 4 Fridays' shadow log entries, not long history.

## 5. What every agent returns

One JSON object per agent, validated by code before it is used:

```json
{
  "agent": "macro",
  "as_of": "2026-12-25T21:20:00Z",
  "bundle_view": {"has_opportunity": "no", "signal": "neutral", "confidence": 40},
  "assets": [
    {"asset": "NVDA", "has_opportunity": "no", "signal": "bearish", "confidence": 55,
     "facts": [{"text": "...", "source": "url", "date": "2026-12-23"}],
     "opinions": [{"text": "...", "source": "url", "date": "2026-12-22"}],
     "inferences": ["..."]}
  ],
  "veto": null
}
```

- `has_opportunity` defaults to `no`; `signal` is bullish, neutral or bearish; `confidence` is 0 to 100.
- `veto` is used only by the Risk agent: `{"reason": "...", "evidence": [...]}`.
- A report that fails validation is dropped and reported, never guessed at.

## 6. The judge (idea from ContestTrade)

One judge scores each report from 100 and **only deducts** points, with reasons:

1. weak or unclear analysis
2. thin or poor-quality evidence (missing sources or dates)
3. weak risk awareness
4. an opportunity call the evidence does not support
5. logical contradictions
6. misused or misread data, or prices not taken from `screen.py`

A weakly argued report counts for less in the combination. (ContestTrade's 7th criterion, track record, is
handled by the scorecard in section 9 instead.)

## 7. Combining into one bundle call (code: `combine.py`)

For each agent report: `asset score = sign(signal) x confidence x judge_score / 100`
(bullish +1, neutral 0, bearish -1).

`bundle score` = bundle-weighted average of asset scores across agents, using agent weights
(start equal: 0.25 each; the two Company & News beliefs share one weight).

Decision, proposed starting values (to be frozen before shadow mode starts, not tuned on results):

| Situation | Rule |
|---|---|
| Not invested | **BUY** only if bundle score >= +35, at least 3 of 4 agents say `has_opportunity: yes`, no veto, no major event within 48 hours, and the manager's stated expected 4-week move is at least **4%** (2x the 2% round trip) |
| Invested | **SELL** if bundle score <= -35, or the Risk agent vetoes, or a hard rule fires |
| Otherwise | **WAIT** |

The gap between +35 and -35 is the buffer against flip-flopping; each flip costs 2%.

**Pullback gate (added 2026-12-22):** an agent BUY also needs the basket in the same pullback zone the rule-based
screen requires: close within 1 ATR of EMA20 and RSI14 between 40 and 55. A high bundle score shows strong
agreement, not where the move is, so this stops the agents from buying into a stretched, late-stage rally.
If those numbers are missing, no agent BUY. SELL and hold are not affected.

## 8. Risk layer

- **Risk agent veto**: blocks a BUY or forces a SELL, with stated evidence.
- **Hard rules in code**, overriding every agent:
  - `screen.py` data quality `FAILED` -> WAIT (no new risk on bad data).
  - Basket down 15% or more from its peak since entry -> SELL.
  - Major event (CPI, FOMC, jobs) within 48 hours -> no BUY.
- Drawdown since entry needs to know whether you hold the bundle and when you bought: a small file,
  `state/position.json`, that you update after each real trade.

## 9. Shadow mode and grading (the only honest test)

- For the first **10 to 20 Fridays**, the agent verdict is reported **next to** the existing rule-based verdict,
  marked SHADOW. You keep acting on the rule-based verdict (or your own judgement), not on the agents.
- Each Friday is logged: both verdicts, every agent's signals, judge scores and the bundle score.
- Each entry is graded **4 weeks later** against what the bundle actually did (net of the 2% round trip for
  trades): correct call, false alarm, missed move.
- Agent weights change only after **20 graded Fridays** per agent, with a capped rule
  (weight x clip(1 + 0.25 x t-statistic, 0.25, 2.0), after ai-hedge-fund's scorecard).
- After shadow mode, you decide whether to switch, keep the rules, or combine them, based on the graded record.

## 10. Usage on the Pro plan

- Today's single-agent run is about $0.44 at list price (counted against Pro usage, not billed).
- Expected: roughly 3 to 6 times that per Friday (4 agents, one twice, plus a judge). To keep it modest:
  step limits per agent, agents read `screen.py` instead of fetching prices, no debate, and agents may run on
  a smaller model than the manager.
- Measure the first real run before deciding anything else.

## 11. Attribution

Agent and skill instructions adapted from TradingAgents (Copyright Tauric Research, Apache License 2.0).
Adapted files keep a header naming the source file and the licence, and the repository gets a `NOTICE` entry.
Ideas, not code, are taken from ContestTrade (judge, beliefs) and ai-hedge-fund (structured signals, scorecard,
master risk).

## 12. Build plan (after approval)

1. `combine.py` + `risk_rules.py` with tests (pure code, offline, same style as `screen.py`).
2. Agent files in `.claude/agents/` and the judge, adapted from TradingAgents, with the output schema.
3. Skill update: run agents in parallel, validate, judge, combine, report SHADOW verdict beside the rule verdict.
4. Shadow log storage and the 4-week grader.
5. One test run by hand, measure usage, then switch the Friday task over.

## 13. Decisions needed from you

1. Starting thresholds: +35 / -35 bundle score, 3 of 4 agents, 4% expected move. Keep or change?
2. Hard rule: SELL at 15% down from peak since entry. Keep or change?
3. Position file: are you happy to update `state/position.json` after each real trade?
4. Shadow log storage: a dedicated branch in this repo that the Friday run commits to, or a log the run sends
   in its notification only?
5. ANTX: keep it on the rule-based screen only for now (it is outside the bundle)?
