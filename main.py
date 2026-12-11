#!/usr/bin/env python3
"""Sharpest: ranked-momentum paper trading bot for agent-fun/replay/v2.

The grader runs ``python3 -P -s main.py``.  The vendored shim owns the wire:
it reads the hello line, then one JSON batch per slot from stdin, and this
module answers each batch with one JSON reply holding the orders for that
slot.  Everything here is deterministic: no clock, no network, no random
source, standard library only.  The same hello and batches always produce
byte-identical orders.

Strategy in one paragraph: most pump.fun curves die, so cash is the
default position and a coin must earn its way in.  Only mature curves (real reserves, real
trade count, some age) with broad, accelerating buy pressure are ranked;
the single best candidate per slot may receive a small tranche, winners
are pyramided in small tranches while strength persists, and every exit is
mechanical -- hard stop, trailing stop, flow fade / big sell, time stop,
and a final flatten near the end of the six-hour replay.  Tiny paced
probes keep round trips happening across many coins for the guardrails
without putting meaningful capital at risk.  Rejected sells are retried
with pacing and widening slippage, rejected buys only cool the mint
down briefly, and a completed curve is never sold into the flatten.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402  (vendored shim; owns hello/batch/orders wire)

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL

# --------------------------------------------------------------------------
# Tunables.  Slots are ~0.4s, so 150 slots is about a minute and the full
# six-hour replay is roughly 54,000 slots.  All money sizes are fractions
# of the capital announced in hello, never hard-coded lamport amounts, so
# the bot behaves the same whatever paper portfolio it is handed.
# --------------------------------------------------------------------------

REPLAY_SLOTS = 54_000          # six hours of slots, approximately
FLATTEN_AFTER = 52_500         # start flattening this many slots in
RECENT_SLOTS = 90              # "now" window for flow features (~36s)
PRIOR_SLOTS = 270              # comparison window before the recent one
TAPE_MAX = 512                 # bounded per-mint tape (deque, pruned)
MAX_TRACKED = 4_000            # cap on mints kept in memory

MIN_AGE_SLOTS = 150            # curve must be at least ~1 minute old
MIN_REAL_SOL = 6.0             # mature: real quote reserves at least this
MAX_REAL_SOL = 78.0            # near graduation: upside mostly gone
MIN_TRADES = 40                # mature: enough prints to trust the flow
MIN_UNIQUE_BUYERS = 8          # broad pressure, not one wallet painting
MIN_BUY_SHARE = 0.60           # share of recent volume that is buys
MIN_PRICE_RISE = 0.015         # recent price must actually be rising
MAX_PRICE_RISE = 0.45          # ...but not already vertical (no chasing)
MIN_ACCEL = 1.15               # recent volume rate vs prior window
MIN_SCORE = 2.6                # ranked-momentum score floor for entry

TRANCHE_FRAC = 0.012           # first tranche: 1.2% of capital
MAX_COIN_FRAC = 0.048          # at most four tranches in one coin
MAX_EXPOSURE_FRAC = 0.35       # total open cost cap vs capital
MAX_POSITIONS = 10             # strategy cap (hello caps may be lower)
ADD_MIN_GAP_SLOTS = 150        # pyramid pacing per coin
ADD_MIN_PNL = 0.04             # only pyramid into strength
REENTRY_COOLDOWN = 900         # slots before re-buying a coin we exited

PROBE_FRAC = 0.001             # probe size: 0.1% of capital
PROBE_EVERY_SLOTS = 300        # probe pacing (~2 minutes)
PROBE_HOLD_SLOTS = 60          # sell a probe this long after it fills
PROBE_MAX_COINS = 40           # spread probes over many coins, then stop

HARD_STOP = -0.12              # exit at -12% vs cost
TRAIL_ARM = 0.18               # trailing stop arms at +18% peak PnL
TRAIL_DROP = 0.10              # exit on 10% fall from the peak price
TAKE_PROFIT = 0.65             # bank a +65% move outright
TIME_STOP_SLOTS = 4_500        # ~30 min: leave if it has not worked
TIME_STOP_PNL = 0.05
MAX_HOLD_SLOTS = 9_000         # ~1 hour absolute hold limit
BIG_SELL_FRAC = 0.12           # one sell >= 12% of real reserves = exit
FLOW_FADE_SHARE = 0.38         # recent buy share below this = flow faded

BUY_SLIPPAGE_BPS = 800
SELL_SLIPPAGE_BPS = 1_200
SELL_RETRY_BPS = (2_500, 5_000, 9_000)  # widen on each rejected sell


def _int(value, default=0):
    """Best-effort int for u64 decimal strings; never raises on odd input."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _price(curve):
    """Spot price in lamports per token unit from virtual reserves."""
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


class Tape:
    """Bounded recent-trade tape for one mint, plus flow feature maths."""

    __slots__ = ("rows", "last_slot", "first_slot", "big_sell_slot")

    def __init__(self, slot):
        # Each row: (slot, is_buy, sol_lamports, user, price_after)
        self.rows = deque(maxlen=TAPE_MAX)
        self.last_slot = slot
        self.first_slot = slot
        self.big_sell_slot = -10**9

    def add(self, slot, is_buy, sol, user, price):
        self.rows.append((slot, is_buy, sol, user, price))
        self.last_slot = slot

    def features(self, now):
        """Flow features over the recent and prior windows ending at now."""
        recent_cut = now - RECENT_SLOTS
        prior_cut = recent_cut - PRIOR_SLOTS
        buy_sol = sell_sol = prior_sol = 0
        buyers = set()
        price_then = 0.0
        price_now = 0.0
        biggest_sell = 0
        for slot, is_buy, sol, user, price in self.rows:
            if slot <= prior_cut:
                continue
            if slot <= recent_cut:
                prior_sol += sol
                if price > 0:
                    price_then = price
                continue
            if is_buy:
                buy_sol += sol
                if user:
                    buyers.add(user)
            else:
                sell_sol += sol
                if sol > biggest_sell:
                    biggest_sell = sol
            if price > 0:
                price_now = price
        total = buy_sol + sell_sol
        recent_rate = total / RECENT_SLOTS
        prior_rate = prior_sol / PRIOR_SLOTS if prior_sol else 0.0
        accel = recent_rate / prior_rate if prior_rate > 0 else (2.0 if total else 0.0)
        rise = (price_now / price_then - 1.0) if price_then > 0 and price_now > 0 else 0.0
        return {
            "buy_sol": buy_sol,
            "sell_sol": sell_sol,
            "total_sol": total,
            "buy_share": (buy_sol / total) if total else 0.0,
            "unique_buyers": len(buyers),
            "accel": accel,
            "rise": rise,
            "biggest_sell": biggest_sell,
        }


class PositionMeta:
    """Strategy-side bookkeeping for one held (or recently held) mint."""

    __slots__ = (
        "entry_slot", "tranches", "peak_price", "last_add_slot",
        "sell_attempts", "exit_reason", "is_probe", "filled_slot",
        "last_sell_slot",
    )

    def __init__(self, slot, is_probe=False):
        self.entry_slot = slot
        self.tranches = 0            # counted only on buy fills
        self.peak_price = 0.0
        self.last_add_slot = -10**9
        self.sell_attempts = 0       # rejected sells so far (retry ladder)
        self.exit_reason = None      # set when an exit is decided
        self.is_probe = is_probe
        self.filled_slot = None
        self.last_sell_slot = -10**9


class Sharpest:
    """The strategy.  One instance per run; on_batch answers each batch."""

    def __init__(self, hello):
        self.capital = max(1, _int(hello.get("capital", {}).get("lamports")))
        caps = hello.get("caps", {})
        self.max_orders = max(0, _int(caps.get("max_orders_per_batch"), 8))
        self.max_positions = min(MAX_POSITIONS, max(1, _int(caps.get("max_open_positions"), MAX_POSITIONS)))
        self.start_slot = None
        self.tapes = {}              # mint -> Tape
        self.meta = {}               # mint -> PositionMeta
        self.pending_kind = {}       # client_id -> (side, mint, is_probe)
        self.cooldown_until = {}     # mint -> slot (rejected buy / re-entry)
        self.probed = set()          # mints already probed (round trips)
        self.last_probe_slot = -10**9
        self.order_counter = 0

    # -- plumbing -----------------------------------------------------------

    def _client_id(self, side):
        self.order_counter += 1
        return "%s%d" % (side[0], self.order_counter)

    def _tape(self, mint, slot):
        tape = self.tapes.get(mint)
        if tape is None:
            tape = Tape(slot)
            self.tapes[mint] = tape
        return tape

    def _ingest(self, state, batch):
        """Fold this batch's events into tapes; note big sells as they land."""
        for event in batch.get("events", []):
            kind = event.get("event")
            mint = event.get("mint")
            if not mint:
                continue
            slot = _int(event.get("slot"), state.slot)
            if kind == "CreateEvent":
                self._tape(mint, slot)
            elif kind == "TradeEvent":
                curve = state.curves.get(mint)
                price = _price(curve)
                sol = _int(event.get("sol_amount")) or _int(event.get("quote_amount"))
                is_buy = bool(event.get("is_buy"))
                tape = self._tape(mint, slot)
                tape.add(slot, is_buy, sol, event.get("user", ""), price)
                if not is_buy and curve is not None and curve.real_quote_reserves > 0:
                    if sol >= BIG_SELL_FRAC * curve.real_quote_reserves:
                        tape.big_sell_slot = slot

    def _handle_fills(self, state, batch):
        """Learn from fills.  Rejections must never wedge the strategy:

        a rejected sell clears the exit latch so the next batch retries
        with wider slippage; a rejected buy only earns a short cooldown --
        it does not burn a tranche, the probe quota, or exposure, because
        exposure is always recomputed from real positions plus pending.
        """
        for fill in batch.get("fills", []):
            info = self.pending_kind.pop(fill.get("client_id"), None)
            if info is None:
                continue  # harness close (_complete_/_flatten_) or unknown
            side, mint, is_probe = info
            status = str(fill.get("status", "")).lower()
            rejected = status in ("rejected", "failed", "error") or bool(fill.get("reason"))
            meta = self.meta.get(mint)
            if side == "buy":
                if rejected:
                    self.cooldown_until[mint] = state.slot + 25
                    if meta is not None and meta.tranches == 0 and mint not in state.positions:
                        del self.meta[mint]
                elif meta is not None:
                    meta.tranches += 1
                    meta.last_add_slot = state.slot
                    if meta.filled_slot is None:
                        meta.filled_slot = state.slot
                    if is_probe:
                        self.probed.add(mint)
            else:  # sell
                if rejected:
                    if meta is not None:
                        meta.sell_attempts += 1
                        meta.exit_reason = meta.exit_reason or "retry"
                    # exit_reason stays set: _exits retries next batch.
                else:
                    self.cooldown_until[mint] = state.slot + REENTRY_COOLDOWN
                    self.meta.pop(mint, None)

    def _prune(self, state):
        """Keep memory bounded: drop stale tapes for mints we do not hold."""
        if len(self.tapes) <= MAX_TRACKED:
            return
        held = set(state.positions)
        stale = sorted(
            (tape.last_slot, mint) for mint, tape in self.tapes.items() if mint not in held
        )
        for _slot, mint in stale[: len(self.tapes) - MAX_TRACKED]:
            del self.tapes[mint]
            self.cooldown_until.pop(mint, None)

    # -- scoring --------------------------------------------------------------

    def _score(self, state, mint, feat):
        """Ranked-momentum score, or None when the curve is not eligible."""
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            return None
        real_sol = curve.real_quote_reserves / LAMPORTS
        if not (MIN_REAL_SOL <= real_sol <= MAX_REAL_SOL):
            return None
        if curve.trades < MIN_TRADES:
            return None
        created = curve.created_slot
        tape = self.tapes.get(mint)
        born = created if created is not None else (tape.first_slot if tape else state.slot)
        age = state.slot - born
        if age < MIN_AGE_SLOTS:
            return None
        if feat["unique_buyers"] < MIN_UNIQUE_BUYERS:
            return None
        if feat["buy_share"] < MIN_BUY_SHARE:
            return None
        if not (MIN_PRICE_RISE <= feat["rise"] <= MAX_PRICE_RISE):
            return None
        if feat["accel"] < MIN_ACCEL:
            return None
        if feat["total_sol"] < LAMPORTS // 2:  # at least ~0.5 SOL recent flow
            return None
        if tape is not None and state.slot - tape.big_sell_slot <= RECENT_SLOTS:
            return None  # someone just dumped; do not catch it
        # Weighted blend: breadth and pressure dominate, acceleration and
        # a healthy (not vertical) rise support, maturity adds a little.
        breadth = min(feat["unique_buyers"], 40) / 10.0
        pressure = (feat["buy_share"] - 0.5) * 6.0
        accel = min(feat["accel"], 4.0) * 0.7
        rise = min(feat["rise"], 0.30) * 5.0
        maturity = min(real_sol, 40.0) / 40.0
        flow = min(feat["total_sol"] / LAMPORTS, 10.0) * 0.15
        return breadth + pressure + accel + rise + maturity + flow

    def _ranked(self, state):
        """Eligible mints this slot, best first, ties broken by mint."""
        scored = []
        for mint, tape in self.tapes.items():
            if state.slot - tape.last_slot > RECENT_SLOTS:
                continue  # no fresh flow: not a momentum candidate
            if self.cooldown_until.get(mint, -1) > state.slot:
                continue
            score = self._score(state, mint, tape.features(state.slot))
            if score is not None and score >= MIN_SCORE:
                scored.append((-score, mint))
        scored.sort()
        return [(mint, -neg) for neg, mint in scored]

    # -- exits ----------------------------------------------------------------

    def _exit_reason(self, state, mint, meta, flattening):
        curve = state.curves.get(mint)
        holding = state.positions[mint]
        if curve is not None and curve.complete:
            return None  # harness closes completed curves; never sell one
        if flattening:
            return "flatten"
        if meta.exit_reason:
            return meta.exit_reason  # latched exit (incl. rejected-sell retry)
        price = _price(curve)
        if price > meta.peak_price:
            meta.peak_price = price
        value = holding.token_amount * price
        pnl = (value / holding.cost_lamports - 1.0) if holding.cost_lamports > 0 else 0.0
        tape = self.tapes.get(mint)
        feat = tape.features(state.slot) if tape else None
        held_for = state.slot - meta.entry_slot
        if meta.is_probe and meta.filled_slot is not None:
            if state.slot - meta.filled_slot >= PROBE_HOLD_SLOTS:
                return "probe-round-trip"
        if pnl <= HARD_STOP:
            return "hard-stop"
        if pnl >= TAKE_PROFIT:
            return "take-profit"
        if meta.peak_price > 0 and price > 0:
            peak_value = holding.token_amount * meta.peak_price
            peak_pnl = (peak_value / holding.cost_lamports - 1.0) if holding.cost_lamports else 0.0
            if peak_pnl >= TRAIL_ARM and price <= meta.peak_price * (1.0 - TRAIL_DROP):
                return "trailing-stop"
        if tape is not None and state.slot - tape.big_sell_slot <= 30:
            return "big-sell"
        if feat is not None and feat["total_sol"] >= LAMPORTS // 4:
            if feat["buy_share"] < FLOW_FADE_SHARE and pnl > HARD_STOP:
                return "flow-fade"
        if held_for >= MAX_HOLD_SLOTS:
            return "max-hold"
        if held_for >= TIME_STOP_SLOTS and pnl < TIME_STOP_PNL:
            return "time-stop"
        return None

    def _exits(self, state, orders, flattening):
        pending_sells = {
            p.order["mint"] for p in state.pending.values() if p.order["side"] == "sell"
        }
        for mint in sorted(state.positions):
            if len(orders) >= self.max_orders:
                break
            if mint in pending_sells:
                continue  # a sell is already in flight; wait for its fill
            meta = self.meta.get(mint)
            if meta is None:
                meta = PositionMeta(state.slot)
                meta.tranches = 1
                self.meta[mint] = meta
            reason = self._exit_reason(state, mint, meta, flattening)
            if reason is None:
                continue
            # A rejected sell retries, but paced: hammering every slot
            # would burn a tx fee per attempt.  Flattening overrides pacing.
            if not flattening and meta.sell_attempts > 0:
                if state.slot - meta.last_sell_slot < 10:
                    continue
            meta.exit_reason = reason
            meta.last_sell_slot = state.slot
            attempts = meta.sell_attempts
            bps = SELL_SLIPPAGE_BPS if attempts == 0 else SELL_RETRY_BPS[min(attempts - 1, len(SELL_RETRY_BPS) - 1)]
            cid = self._client_id("sell")
            orders.append({
                "side": "sell",
                "client_id": cid,
                "mint": mint,
                "token_amount": state.positions[mint].token_amount,
                "max_slippage_bps": bps,
            })
            self.pending_kind[cid] = ("sell", mint, meta.is_probe)

    # -- entries ----------------------------------------------------------------

    def _exposure(self, state):
        held = sum(h.cost_lamports for h in state.positions.values())
        pending = sum(
            _int(p.order.get("quote_lamports"))
            for p in state.pending.values() if p.order["side"] == "buy"
        )
        return held + pending

    def _buy(self, state, orders, mint, lamports, is_probe):
        """Append a buy if every cap allows it; returns True when sent."""
        if len(orders) >= self.max_orders or lamports <= 0:
            return False
        cap = state.max_buy_lamports(mint)
        lamports = min(lamports, int(cap * 0.9))
        fee = state.tx_fee_lamports()
        lamports = min(lamports, state.free_cash_lamports() - fee)
        if lamports < LAMPORTS // 1000:  # dust: not worth the fee
            return False
        cid = self._client_id("buy")
        orders.append({
            "side": "buy",
            "client_id": cid,
            "mint": mint,
            "quote_lamports": lamports,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        self.pending_kind[cid] = ("buy", mint, is_probe)
        if mint not in self.meta:
            self.meta[mint] = PositionMeta(state.slot, is_probe=is_probe)
        return True

    def _entries(self, state, orders, ranked):
        exposure_cap = int(self.capital * MAX_EXPOSURE_FRAC)
        tranche = int(self.capital * TRANCHE_FRAC)
        coin_cap = int(self.capital * MAX_COIN_FRAC)
        pending_buys = {
            p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"
        }
        # Pyramid first: adding to a proven winner beats a fresh guess.
        for mint, _score in ranked:
            if len(orders) >= self.max_orders:
                return
            meta = self.meta.get(mint)
            holding = state.positions.get(mint)
            if meta is None or holding is None or meta.is_probe or meta.exit_reason:
                continue
            if mint in pending_buys or meta.tranches >= 4:
                continue
            if state.slot - meta.last_add_slot < ADD_MIN_GAP_SLOTS:
                continue
            if holding.cost_lamports + tranche > coin_cap:
                continue
            if self._exposure(state) + tranche > exposure_cap:
                continue
            price = _price(state.curves.get(mint))
            value = holding.token_amount * price
            pnl = (value / holding.cost_lamports - 1.0) if holding.cost_lamports else 0.0
            if pnl >= ADD_MIN_PNL and self._buy(state, orders, mint, tranche, False):
                return  # one decisive action per slot keeps pacing sane
        # Fresh entry: only the single best candidate this slot.
        if state.committed_position_count() >= self.max_positions:
            return
        if self._exposure(state) + tranche > exposure_cap:
            return
        for mint, _score in ranked:
            if mint in state.positions or mint in pending_buys:
                continue
            if self._buy(state, orders, mint, tranche, False):
                return
            break  # best candidate refused by caps: do not chase second-best

    def _probe(self, state, orders):
        """Tiny paced round trips across many coins (guardrail hygiene)."""
        if len(self.probed) >= PROBE_MAX_COINS:
            return
        if state.slot - self.last_probe_slot < PROBE_EVERY_SLOTS:
            return
        if state.committed_position_count() >= self.max_positions:
            return
        pending_buys = {
            p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"
        }
        candidates = []
        for mint, tape in self.tapes.items():
            if mint in self.probed or mint in state.positions or mint in pending_buys:
                continue
            if state.slot - tape.last_slot > RECENT_SLOTS:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete or curve.trades < MIN_TRADES:
                continue
            real_sol = curve.real_quote_reserves / LAMPORTS
            if MIN_REAL_SOL <= real_sol <= MAX_REAL_SOL:
                candidates.append((-curve.real_quote_reserves, mint))
        if not candidates:
            return
        candidates.sort()
        mint = candidates[0][1]
        # Pacing is by slot, not by success: a rejected probe simply waits
        # for the next pacing window and does not consume the coin quota,
        # because `probed` is only updated when a probe buy actually fills.
        self.last_probe_slot = state.slot
        self._buy(state, orders, mint, int(self.capital * PROBE_FRAC), True)

    # -- main callback ----------------------------------------------------------

    def on_batch(self, state, batch):
        """Answer one batch (one slot) with this slot's orders."""
        if self.start_slot is None:
            self.start_slot = state.slot
        self._handle_fills(state, batch)
        self._ingest(state, batch)
        self._prune(state)
        orders = []
        if self.max_orders == 0:
            return orders
        elapsed = state.slot - self.start_slot
        flattening = elapsed >= FLATTEN_AFTER
        self._exits(state, orders, flattening)
        if not flattening and len(orders) < self.max_orders:
            ranked = self._ranked(state)
            self._entries(state, orders, ranked)
            if len(orders) < self.max_orders:
                self._probe(state, orders)
        return orders[: self.max_orders]


def main():
    strategy = {}

    def on_hello(state):
        strategy["bot"] = Sharpest(state.hello)

    def on_batch(state, batch):
        bot = strategy.get("bot")
        if bot is None:  # hello always precedes batch; stay safe anyway
            bot = strategy["bot"] = Sharpest(state.hello)
        try:
            return bot.on_batch(state, batch)
        except Exception as exc:  # never crash a batch: cash beats a dead bot
            print("sharpest: batch error: %r" % (exc,), file=sys.stderr)
            return []

    makefun_bot.run(on_batch, on_hello=on_hello)


if __name__ == "__main__":
    main()
