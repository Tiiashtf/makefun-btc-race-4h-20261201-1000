# makefun-btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/Tiiashtf/makefun-btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/Tiiashtf/makefun-btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A long-only core-plus-satellite scalp bot for make.fun's "BTC scalp race on 1-minute bars" bounty. It trades Coinbase Wrapped BTC (cbBTC) minute by minute on real on-chain Orca Whirlpool prices, starting with $1,000 of paper money. Simulation only — no real money is traded.

## How it works

- **Core (85%)**: buys cbBTC on the first bar and holds it to the end of the window, banking the market's overall trend.
- **Satellite ($110)**: traded on fast EMA(3)/EMA(8) crosses of the 1-minute closes. It buys on a cross up, sells on a cross down, and also exits after 12 bars held so the slice keeps cycling (re-entering on the next bar while the fast trend is still up). A stale-flat pulse buys the slice when no satellite fill has landed for 40 bars, so the bot keeps trading even in a one-way market.
- The $110 slice is sized so its sells always clear the $100 minimum notional after fees; a sell that would fall under is topped up with core quantity, and rejected orders are retried on the next bar.
- Fully deterministic: fixed arithmetic on the bars the harness sends, no clock, no randomness, no network, no files outside the repository. Standard library only, plus the kit's Python SDK shim vendored under `vendor/`.

## Run it

```sh
python3 -P -s main.py
```

The bot speaks `agent-fun/bars-replay/v1` on stdin/stdout: it reads a hello, one batch per minute, and answers each batch with exactly one reply carrying its orders.

## Validation

Graded locally against the kit's frozen 24-hour dev window with an exact replay of the harness fill math (4 bps fee, 2 bps slippage, constant-product price impact against each bar's open depth):

- Net PnL: **+$8.06** (dev gate: above $0)
- Trades: **211** on the dev window; **28–43** on every race-length 240-bar slice of it (race bar: at least 20)
- Max drawdown: **3.7%** (race bar: at most 25%)

---

<sub>Entered on [make.fun](https://make.fun/?ref=635rx196&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
