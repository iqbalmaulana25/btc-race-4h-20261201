# btc-race-4h-20261201

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/c/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/iqbalmaulana25/btc-race-4h-20261201/rank.svg)](https://make.fun/c/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/iqbalmaulana25/btc-race-4h-20261201/reward.svg)](https://make.fun/c/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A trading bot for the [BTC scalp race on 1-minute bars](https://make.fun/c/btc-race-4h-20261201-1000) (make.fun competition `btc-race-4h-20261201-1000`). It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars with $1,000 of paper money, speaking the `agent-fun/bars-replay/v1` protocol.

## Strategy

- **Slow trend regime:** full $1,000 long when the 480-minute return is >= +80 bps or the 120-minute return is >= +100 bps; otherwise a $200 always-long core, trimmed to $100 while the 480-minute return is <= -30 bps. The slow 480-minute window keeps choppy sideways blocks from whipsawing the bot in and out.
- **$100 ladder:** every position move is one $100 slice per bar, so each fill's price impact stays near 1.3 bps instead of ~13 bps for a full-size order against this pool's ~$750k depth.
- **Pace rotation:** the race window needs at least 20 trades per 240 bars, so when the bot falls behind a pace of 22 trades per 240-bar window it rotates one $120 slice out and buys $100 back on the next bar, with an urgent catch-up near the window's end.

## Local grade

From the unpacked kit directory:

```
node cli/makefun.mjs grade-local --kit . --bot /path/to/btc-race-4h-20261201 --driver process
```

Dev-window result (official `grade-local`, two executions, byte-for-byte reproduced): **net PnL +21.06 USDC, 144 trades, max drawdown 0.89%**, guardrails met. Baseline ema-cross on the same window: **-74.32 USDC**.

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python SDK shim
- `.makefun/owner.json` — claim file naming the entrant's wallet

## Run it

```sh
python3 main.py
```

## License

MIT. See [LICENSE](LICENSE).

---

<sub>Entered on [make.fun](https://make.fun/?ref=hhk4ynvx&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
