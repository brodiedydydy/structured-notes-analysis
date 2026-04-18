# Debate Trader — 5v5 Bull/Bear Prototype

A multi-agent paper trading system where 5 bull agents and 5 bear agents
debate stock positions, a judge synthesizes the debate, and a track-record-
weighted vote determines portfolio actions. $100,000 simulated capital.

## Architecture

```
                    ┌──────────────────────────┐
                    │   Daily Session Runner   │
                    └────────────┬─────────────┘
                                 │
          ┌──────────────────────┼──────────────────────┐
          │                      │                      │
          ▼                      ▼                      ▼
    ┌───────────┐          ┌───────────┐         ┌───────────┐
    │  Watchlist│          │  Position │         │   Macro   │
    │   Scout   │          │   Review  │         │  Context  │
    └─────┬─────┘          └─────┬─────┘         └─────┬─────┘
          └────────────┬─────────┴───────────────┬─────┘
                       │                         │
                       ▼                         ▼
              ┌───────────────────────────────────────┐
              │        DEBATE ROUND (per ticker)       │
              │                                        │
              │   5 Bulls (free-for-all)              │
              │   5 Bears (free-for-all)              │
              │   Each writes a thesis with conviction │
              └───────────────────┬────────────────────┘
                                  │
                                  ▼
                       ┌───────────────────┐
                       │   Judge Agent     │
                       │   (synthesizes)   │
                       └─────────┬─────────┘
                                 │
                                 ▼
                       ┌───────────────────┐
                       │  Weighted Vote    │
                       │  (track record →  │
                       │   agent weights)  │
                       └─────────┬─────────┘
                                 │
                                 ▼
                       ┌───────────────────┐
                       │   Portfolio Mgr   │
                       │  Executes trades  │
                       └─────────┬─────────┘
                                 │
                                 ▼
                       ┌───────────────────┐
                       │  Update Track     │
                       │  Records & State  │
                       └───────────────────┘
```

## Key design decisions

**Free-for-all debate.** All 10 agents (5 bulls, 5 bears) submit a thesis
independently per ticker. No turn-taking, no rebuttals in v1 — keeps API
costs and latency manageable. (v2 can add a 2nd round where each agent
sees the other side and updates.)

**Weighted voting via track record.** Each agent starts with weight = 1.0.
After every closed trade, agents that voted with the winning side get
their weight nudged up; agents that voted against get nudged down.
Bounded between 0.25 and 4.0 to prevent any single agent dominating
or being silenced.

**Judge agent.** A neutral synthesizer that reads all 10 theses and the
weighted vote, produces a structured trade recommendation. Judge does
NOT vote — it summarizes and proposes sizing.

**Cost discipline.** Each ticker debate = ~11 LLM calls (10 agents + 1
judge). Daily session with 5 tickers reviewed = ~55 calls. Use Haiku
for the agents, Sonnet/Opus for the judge.

## Files

- `debate_trader/core/` — Portfolio, market data, trade execution, state
- `debate_trader/agents/` — Bull, bear, judge agent runners
- `debate_trader/prompts/` — Persona prompts (5 bulls, 5 bears, judge)
- `data/` — Persistent state (portfolio.json, track_records.json, trade_log.md)
- `run_session.py` — Main entry point
- `scale_to_25v25.md` — How to extend the prototype

## Quickstart

```bash
# 1. Install
pip install -r requirements.txt

# 2. Set API key
export ANTHROPIC_API_KEY=sk-ant-...

# 3. Initialize portfolio ($100k cash, no positions)
python run_session.py init

# 4. Run a session (debates a watchlist of tickers)
python run_session.py run --tickers MSFT,NVDA,PLTR,MU,AVGO

# 5. Review results
cat data/trade_log.md
cat data/portfolio.json

# Optional: dry-run (no API calls, uses mock responses — useful for testing)
python run_session.py run --tickers MSFT,NVDA --dry-run
```

## Running constraints (matches your personal rules)

- Max position: 12% of NAV
- Max sector concentration: 35%
- Cash floor: 5%
- Min hold: 3 trading days unless stop triggers
- Stop-loss: trailing -8% from entry OR -15% absolute
- Universe: US-listed equities + ADRs only (no options, no crypto, no leverage)
- Sectors: Tech/AI, Semis, Healthcare, Financials preferred

## Personas

**Bulls:** Momentum Mike, Value Victor, Growth Grace, Moat Max, Catalyst Cathy

**Bears:** Short-Seller Sam, Valuation Val, Macro Mindy, Fraud-Finder Fred, Reversion Rita

See `debate_trader/prompts/personas.py` for the full prompt templates.
