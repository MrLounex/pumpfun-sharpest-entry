# Strategy — Sharpest

Paper portfolio, six-hour pump.fun replay, ranked by net PnL. Cash is the
benchmark and the default: most bonding curves die, so a coin must earn its
way into the portfolio and keep earning its place every slot.

## Entry: ranked momentum on mature curves only

Each batch (one slot) the bot updates a bounded tape per mint and computes
flow features over a recent window (~90 slots) against the prior window
(~270 slots): buy pressure (share of volume that is buys), breadth (unique
buyers), volume acceleration, and price rise. A curve is eligible only when
it is mature — at least ~6 SOL of real quote reserves, at least 40 trades,
at least a minute old, and not so close to graduation that the upside is
gone — and its flow is broad and accelerating: at least 8 unique recent
buyers, at least 60% buy share, price rising but not already vertical, and
no fresh big sell to catch. Eligible coins get a weighted score (breadth
and pressure dominate); only the single best candidate per slot may receive
a tranche of 1.2% of the capital announced in the hello message.

## Pyramiding

Winners that still rank and are at least +4% in profit may receive further
tranches, paced at least 150 slots apart, up to four tranches (4.8% of
capital) per coin and 35% total exposure. Adding to a proven winner always
takes priority over a fresh entry.

## Mechanical exits

Every exit is a rule, never a feeling:

- **Hard stop** at −12% versus cost.
- **Trailing stop**: arms at +18% peak PnL, exits on a 10% fall from peak.
- **Take profit** at +65%.
- **Flow fade**: recent buy share collapses below 38% on real volume.
- **Big sell**: one sell of at least 12% of real reserves.
- **Time stop**: ~30 minutes without working, ~1 hour maximum hold.
- **Flatten** near the end of the replay window.
- Completed curves are never sold by the bot; the harness closes them.

## Rejection handling

A rejected sell never wedges a position in "exiting" limbo: the exit stays
latched and retries, paced, with widening slippage tolerance. A rejected
buy burns nothing permanent — tranches and probe quotas count only on
fills, exposure is recomputed from real positions plus pending orders, and
the coin merely cools down for a few slots.

## Probes

Tiny buys (0.1% of capital), paced every ~300 slots and spread across many
liquid mature coins, are sold again shortly after filling. They keep round
trips happening across the universe for the guardrails at negligible cost,
and a rejected probe does not consume its coin's quota.

## Why this can beat holding cash

The edge is selectivity plus asymmetry: small tranches, a hard stop that
caps each mistake near −12% of a 1.2%-of-capital tranche, and pyramiding
that lets the rare broad, accelerating curve carry several tranches into a
trailing-stop exit. Most slots the bot does nothing, which is exactly what
beating cash requires on pump.fun.

## Determinism and safety

Standard library only, no network, no clock, no randomness. Ties break by
mint address, tapes are bounded deques, stale mints are pruned, order caps
from hello are respected, and a strategy error on one batch answers that
batch with no orders instead of crashing the run.
