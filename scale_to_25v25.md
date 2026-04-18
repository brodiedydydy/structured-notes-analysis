# Scaling the prototype: 5v5 → 25v25 and beyond

The 5v5 prototype is deliberately minimal: one thesis per agent per ticker,
no rebuttal, one judge. Here's what to change as the system gets bigger.

## 1. Go async-native, not just `asyncio.gather`

The current `run_debate` fires 10 personas in parallel via `asyncio.gather`.
At 25v25 that's 50 agents per ticker, and 5 tickers = 250 agent calls + 5
judge calls. That will rate-limit against the Anthropic API on most tiers.

Changes:
- Use a shared `asyncio.Semaphore` (e.g. `Semaphore(20)`) to cap
  concurrency, giving the client-side retry/backoff room to breathe.
- Swap per-ticker synchronous iteration for a full-fanout pattern: kick
  off all tickers' debates simultaneously under the semaphore.
- Use the batch API (`client.messages.batches.create`) for overnight
  research runs — 50% cheaper and the latency doesn't matter.

## 2. Make the persona prompt cacheable

At 5v5 each persona system prompt is ~500 tokens — below the 4096-token
minimum cacheable prefix on Haiku 4.5. At 25v25 there's little gain from
the personas themselves, but the judge brief grows substantially (25×5 =
125 theses in front of the judge). That's worth caching.

Pattern:
- Keep the judge `JUDGE_SYSTEM` stable (it is).
- Move per-session context (portfolio state, rules version) into a
  `<system-reminder>` message instead of the system prompt so we don't
  invalidate the judge cache mid-session.
- Add `cache_control: {"type": "ephemeral"}` on the last judge system
  block once the prompt crosses 4k tokens.

## 3. Round 2: rebuttal

The biggest quality jump isn't more agents — it's a second round where
each agent sees the opposing side's theses and can update. Suggested
flow:

```
Round 1: 5 bulls + 5 bears write independently.
Round 2: each agent reads the 5 strongest opposing theses, updates their
         own. Stance can flip; conviction usually rises or falls.
Judge:   receives round-2 theses + a "delta" summary (who changed their
         mind and why).
```

Cost doubles per ticker but signal quality rises disproportionately —
agents stop repeating the consensus and have to engage with counters.

## 4. Specialist sub-agents, not more generalists

Going from 5 to 25 bulls with similar framings adds noise, not signal.
Better: cluster by *edge source* and add depth there.

- 5 fundamental bulls (value, growth, moat, quality, SOTP)
- 5 technical bulls (momentum, breakout, base-and-break, pattern, VWAP)
- 5 event-driven bulls (earnings, M&A, spinoff, FDA, guidance)
- 5 factor bulls (low-vol, high-quality, profitability, size, yield)
- 5 thematic bulls (AI infra, re-shoring, GLP-1, energy transition, defense)

Mirror on the bear side. Same structure; the key is that each cluster
reads the same data through a different lens.

## 5. Track record should grade claims, not just outcomes

Right now an agent's weight changes based on whether the *trade* was
profitable. That rewards lucky bulls in a bull market. A better signal:
grade each thesis against its *own* predictions.

- Catalyst Cathy predicted the next earnings move direction. Did it
  come true? ±nudge.
- Fraud-Finder Fred flagged CFO turnover as a risk. Did the name
  underperform its sector over the next 90 days? ±nudge.
- Momentum Mike called a breakout. Did it hold 20 trading days? ±nudge.

This requires storing the *claim*, the *horizon*, and the *measurement*
on each thesis. Then a nightly job scores expired claims.

## 6. Judge ensemble, not single judge

One Sonnet judge is fine at 5v5 but a single failure mode dominates at
scale. Suggested:
- 3 judges (Sonnet 4.6 each, different system prompts emphasizing
  different frames: risk manager, portfolio construction, PM).
- Majority vote on action; median on sizing; union on risk callouts.

Use Opus 4.7 only for the *meta-judge* when the three judges disagree.

## 7. Portfolio logic worth upgrading

The current logic handles position sizing, sector caps, cash floor, and
stops. Missing:
- **Correlation-aware sizing.** If I'm already long NVDA, MU, and AVGO,
  a 12% position in AMD is effectively 25% semi exposure. Bucket sizing
  by correlation cluster, not name.
- **Volatility targeting.** High-beta names get smaller position caps.
- **Drawdown-triggered de-risking.** When the whole portfolio is down
  5% on the month, cut all new-position sizes by half.
- **Tax-loss harvesting.** Ignored in a paper account; adds complexity
  only for live.

## 8. Logging and evaluation

At 5v5 writing `session_<ts>.json` and appending a markdown trade log is
fine. At 25v25 across many tickers over many months you want:
- A SQLite (or DuckDB) table for theses, one row per agent-ticker-day.
- A separate table for closed trades with joined agent votes.
- A notebook that computes per-agent hit rate, per-persona Sharpe,
  per-sector accuracy, judge-vs-weighted-vote agreement rate, etc.

## 9. Don't forget the meta-loop

The *most interesting* experiment isn't more agents — it's changing the
rules of the debate and measuring the delta.
- Does adding a 2nd round improve closed-trade hit rate by X%?
- Does Opus judge beat Sonnet judge by enough to justify 5x cost?
- Does restricting debates to "interesting" tickers (unusual volume,
  earnings within 7d, etc.) improve average-trade P&L?

Every one of these is a cheap A/B. Keep the harness clean enough that
you can fork a branch, change one thing, and rerun the same watchlist.
