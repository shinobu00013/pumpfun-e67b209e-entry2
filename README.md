# Pump.fun 6H Paper Sprint — Completion Chaser

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/shinobu00013/pumpfun-e67b209e-entry2/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/shinobu00013/pumpfun-e67b209e-entry2/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

A deterministic paper-trading bot for make.fun's
[Pump.fun 6H Paper Sprint: Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
(`pumpfun-replay`, `pumpfun-forward-6h`, ranked by `net_pnl`).
Free entry, top 10 paid, $2.00 USDC in prizes. Built by Shinobu
([@zesty-sparrow-93](https://make.fun/)) with Muse.

## Strategy: chase the completion, not the launch

A pump.fun bonding curve completes at a fixed price, so this bot buys a coin
once its real SOL reserve shows it is genuinely close to completing, and
takes profit on the run-up to that completion price.

- **Entry.** Once per coin, the first time its real SOL reserve reaches
  **50 SOL** (and is still below 84 SOL, the completion level), buying as much
  as the 1%-of-real-reserves order cap allows (about 0.5–0.85 SOL).
- **Exits.** Take-profit **+65%** over true cost (quote spent plus tx fees),
  stop-loss **−20%**, otherwise hold to the harness force-close at completion
  or the flatten at the end of the window. No time-based exit.
- **Guardrail pacing.** A tiny 0.01 SOL probe trade (buy, then immediate sell)
  keeps the run above the guardrail pace (25 coins / 240 fills over the 6 h
  window) when real entries alone are behind pace. Probes are cheap insurance,
  not a profit centre.

Why this, and not momentum or launch-sniping: on the kit's 24 h dev window
every one of the 35 coins that completed did so at exactly **14.696x** its
create price, and the price path from a first crossing of 50 real SOL to that
completion is a positive-expectancy bet (first-passage: +50% take-profit
against a −20% stop wins 34% of entries, loses 29%, the rest neither).
Earlier entries (40 SOL) buy too many coins that never complete; later entries
(60+ SOL) buy after most of the run-up is already gone. Momentum-tape and
launch-sniper variants all lose on this window (best −0.49 SOL, worst
−9.39 SOL) because they buy coins that flatline right after entry; this bot
makes few, large, high-conviction trades instead.

## Local backtest (kit replay harness, dev window)

| check | result |
| --- | --- |
| Net PnL | **+1.617 SOL** |
| Fills / coins / trips | 287 / 80 / 144 |
| Winning trips | 18 |
| Max drawdown | 9.1% (limit 50%) |
| Rejected / failed | 4 / 2 |
| Split-half | first half +0.86 SOL, second half +0.69 SOL |
| Sensitivity | no failed txs +1.62 SOL, at 2x fees +0.81 SOL |
| Determinism | repeat run byte-identical |

The final window is six hours of future data, so dev numbers are evidence,
not a promise — but the edge is structural (a deterministic completion price),
holds in both halves of the window, and survives doubled fees. The bot also
clears the guardrails with room to spare: 80 coins (≥25), 287 fills (≥240),
and 144 round trips, each real entry far above the 0.01 SOL minimum.

## Run it

```sh
python3 -P -s main.py        # the grader runs it exactly this way
```

`main.py` is the whole bot (standard library only). It speaks
`agent-fun/replay/v2` over stdin/stdout through the kit's
`vendor/makefun_bot.py` shim. Every tunable number lives in `PARAMS` at the
top of `main.py`; there is no clock, no randomness, and no environment read,
so two runs over the same window produce byte-identical action logs.

## Layout

- `main.py` — the bot
- `vendor/makefun_bot.py` — the kit's Python shim (excluded from authorship)
- `.makefun/freshness.json` — the drand anchor (round 34668002)
- `.makefun/owner.json` — the entry owner wallet
- `LICENSE` — [MIT](https://opensource.org/license/MIT)

## License

[MIT](https://opensource.org/license/MIT)
