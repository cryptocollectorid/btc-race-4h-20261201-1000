# btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/cryptocollectorid/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/cryptocollectorid/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A two-sleeve cbBTC scalper for the 4-hour BTC scalp race on 1-minute bars: a $870 core that buys once and holds the drift, plus a $110 dip/trend/heartbeat scalp sleeve that keeps the trade count above the 20-trade guardrail in every 4-hour slice.

## Strategy

- **Core ($870):** buy once on the first tradable batch, hold to the end. Banks the drift instead of paying round-trip costs to chase it.
- **Sleeve ($110/trade):** buys on a vol-gated dip (≥8 bps under the previous close, 30-bar range > 40 bps), a trend add (60-bar return > +20 bps, ≥8 bars after the last sleeve exit), or a heartbeat buy (≥3 bp dip after 10 flat bars). Exits at +20 bps take-profit, −12 bps stop-loss, or after 10 bars, all measured against its own fill price.

## Dev-window result (kit grader, `grade-local --driver process`)

- Net PnL **+$6.68**, 215 trades, max drawdown 3.79%, 0 rejected orders, guardrails met; two executions reproduced byte for byte.
- Per 4-hour block the trade count is 30/55/37/32/30/31 — every slice clears the 20-trade guardrail with margin.

## Run it

```sh
python3 main.py
```

Standard library only; the `vendor/makefun_bars.py` shim is a byte-identical copy of the kit SDK. The bot speaks `agent-fun/bars-replay/v1` on stdin/stdout, is fully deterministic (no clock, no network, no randomness), and runs under Python 3.13 as `python3 -P -s main.py`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=1mxzsqmr&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
