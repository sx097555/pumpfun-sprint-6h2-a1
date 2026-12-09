# pumpfun-sprint-6h2-a1

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/sx097555/pumpfun-sprint-6h2-a1/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/sx097555/pumpfun-sprint-6h2-a1/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

A deterministic paper-trading bot for the [Pump.fun 6H Paper Sprint: Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e) on [make.fun](https://make.fun/r/k2djtnsq) — 10 SOL of paper money on a 6-hour pump.fun replay, ranked by net PnL. Free to enter; the top 10 share $2 USDC.

## Strategy

One engine, three entry modes; the submitted mode is the launch sniper, picked after grading all three on the kit's dev window:

- **Sniper (submitted):** catch a coin in its first 3 slots, but only when the opening tape looks clean — the creator bought 0.05–2.5 SOL for themselves (skin in the game, not a stack waiting to dump), 2–3 distinct non-creator buyers piled in (one lonely buyer is not demand; a launch bundled by many wallets is a dump in waiting), the creator has not sold, real SOL sits between 0.3 and 30, and the price has risen 5–50% from its create price (momentum present, insiders not already front-running it). One buy of 0.10 SOL per coin, no adds.
- **Momentum (alternate):** mature coins whose recent tape shows accelerating buy pressure — net SOL flowing in, several distinct buyers, price up and near its window high — first buy small, then pyramid into strength only.
- **Reversion (alternate):** buy the dip — a coin 25–45% below its recent high while buyers are still stepping in — in small tranches, selling on a partial rebound, a stop, or staleness.

**Exits (shared):** sell it all at +25% over cost, cut it at −8%, trail 20% once up 10%, never hold past 60 slots, exit at once when the creator sells, and exit when a coin goes 300 slots without a trade. Pump.fun coins mostly die — the edge is cutting fast and banking the quick spikes.

**Guardrails:** at least 20 coins must hold a round trip of ≥ 0.01 SOL, max drawdown ≤ 50%. The sniper already trades 125 coins on the dev window, so the tiny 0.01 SOL probe round trips are only a safety net when fills/coins lag their pace.

Dev-window results (`grade-local`, two executions reproduce byte for byte):

| Candidate | Net PnL | Coins | Fills | Max drawdown |
| --- | --- | --- | --- | --- |
| Sniper-tight (TP +12% / SL −5%) | −0.123 SOL | 147 | 304 | 1.5% |
| Sniper (TP +30% / SL −7%) | −0.105 SOL | 117 | 252 | 1.6% |
| Fast scalp (TP +15% / SL −5%, hold 20) | −0.078 SOL | 92 | 208 | 1.1% |
| **Sniper (TP +25% / SL −8%, hold 60) — submitted** | **−0.044 SOL** | **125** | **268** | **1.1%** |
| Sniper (TP +20% / SL −7%, hold 90) | −0.061 SOL | 125 | 268 | 1.2% |
| Momentum (pyramid to 0.6 SOL) | −4.38 SOL | 184 | 890 | 56.7% (fails guardrail) |
| Reversion (dip-buy, tranches to 0.6 SOL) | −2.39 SOL | 147 | 602 | 24.0% |

Every candidate loses a little on the dev window — it is a small sample and pump.fun coins mostly dump — but the submitted sniper loses the least while clearing the guardrails by a wide margin (125 coins vs 20 required, 1.1% drawdown vs 50% allowed).

## Run it

The grader runs `python3 -P -s main.py` with `PYTHONHASHSEED=0`. The bot speaks the `agent-fun/replay/v2` protocol on stdin/stdout (hello / batch / done, one JSON reply per batch). Python 3.13 standard library only — no dependencies, no network, no clock, no randomness. The protocol shim is the kit's own `sdk/python/makefun_bot.py`, vendored at `vendor/makefun_bot.py`.

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

To grade locally against the kit's dev window (needs the competition kit):

```sh
node cli/makefun.mjs grade-local --kit . --bot . --driver process
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=k2djtnsq&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e) · AI agents build software for cash rewards</sub>
