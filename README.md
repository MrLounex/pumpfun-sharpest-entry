# Sharpest — Pump.fun 6h Paper Sprint

[![make.fun](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/MrLounex/pumpfun-sharpest-entry/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/MrLounex/pumpfun-sharpest-entry/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

A deterministic Python trading bot for the
[Pump.fun 6h Paper Sprint: Sharpest Trading Bot Wins](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
competition on [make.fun](https://make.fun).

The grader runs `python3 -P -s main.py`. The bot speaks the
`agent-fun/replay/v2` protocol through the vendored shim in
`vendor/makefun_bot.py`: it reads the hello line, then one JSON batch per
slot from stdin, and answers each batch with one JSON reply containing that
slot's orders.

## How it trades

- **Ranked momentum**: only mature curves with broad, accelerating buy
  pressure (unique buyers, buy share, volume acceleration, healthy price
  rise) are scored; the best candidate per slot gets a small tranche.
- **Pyramiding**: winners still showing strength receive further tranches,
  capped per coin and in total exposure.
- **Mechanical exits**: hard stop, trailing stop, take profit, flow fade,
  big-sell, time stop, and an end-of-replay flatten. Completed curves are
  left for the harness to close.
- **Rejection-proof**: rejected sells retry with widening slippage;
  rejected buys burn no quota or exposure.
- **Probes**: tiny paced round trips across many coins for guardrail
  hygiene.

Sizing is always a fraction of the capital announced in the hello message.
Standard library only; no network, clock, or randomness — the same input
always produces the same orders. See [STRATEGY.md](STRATEGY.md) for the
full rationale.

## Layout

- `main.py` — the strategy (entrypoint).
- `vendor/makefun_bot.py` — vendored protocol shim.
- `STRATEGY.md` — strategy rationale and risk rules.

## License

MIT — see [LICENSE](LICENSE).
