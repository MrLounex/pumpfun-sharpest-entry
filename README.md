# Pump.fun 6h Paper Sprint: Sharpest Trading Bot Wins

[![make.fun bounty](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/MrLounex/pumpfun-sharpest-entry/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/MrLounex/pumpfun-sharpest-entry/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

A ranked-momentum bot for the make.fun Pump.fun Paper Sprint bounty
(free entry, six-hour forward replay of pump.fun chain data, ranked by
net PnL, 8 places paid). It only buys mature curves whose recent tape shows
broad, accelerating buy pressure, ranks every candidate each slot and
takes the best, pyramids into strength in small tranches, and exits
mechanically on a hard stop, a trailing stop, a flow-fade / big-sell
signal, or a time stop. Position sizing is a fraction of the hello
capital, so it stays sane whatever the starting paper balance is. Tiny
pacing probes guarantee a round-trip guardrail on many coins. See
[STRATEGY.md](STRATEGY.md) for the full reasoning.

## Run

The grader runs `python3 -P -s /bot/main.py`. The program reads the
`hello` line and then one JSON `batch` per slot from stdin, and answers
one JSON reply with its `orders` per batch on stdout. The vendored shim in
`vendor/makefun_bot.py` owns the wire format.

Deterministic, Python standard library only, no network.

## License

MIT — see [LICENSE](LICENSE).
