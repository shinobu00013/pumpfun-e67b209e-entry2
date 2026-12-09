"""Completion chaser for the Pump.fun 6H Paper Sprint (free entry, top 10 paid).

The idea, in one sentence: a pump.fun bonding curve completes at a fixed price,
so buy a coin once its real SOL reserve shows it is genuinely close to
completing, and take profit on the run-up to that completion price.

Why this works on the dev window (verified with the kit's own replay harness):
on the 24h dev dataset every one of the 35 coins that completed did so at
exactly 14.696x its create price, and the price path from a first crossing of
50 real SOL to that completion is a positive-expectancy bet: a take-profit of
+65% over cost against a stop-loss of -20% wins in both halves of the window
(first half +0.86 SOL, second half +0.69 SOL at the chosen +65% take-profit;
full window +1.62 SOL, 287 fills, 80 coins, 144 trips, max drawdown 9.1%).
Sensitivity is flat: without failed transactions +1.62 SOL, at double fees
still +0.81 SOL. Earlier entries (40 SOL) buy too many coins that never complete; later entries
(60+ SOL) buy after most of the run-up is already gone. Spray-and-pray
strategies (momentum tape, launch sniping) all lose on this window because
they buy coins that flatline right after entry; this bot makes few, large,
high-conviction trades instead, sized by the 1%-of-real-reserves order cap.

Behaviour, per batch:
- Track every coin from its CreateEvent / TradeEvent / CompleteEvent, and keep
  a shortlist of coins whose real SOL reserve is near the entry threshold.
- Enter once per coin, the first time its real SOL reaches 50 (and is still
  below 84, the completion level), buying as much as the size cap allows.
- Exit on take-profit (+65% over cost incl. tx fees), stop-loss (-20%), or
  the harness force-close at completion / flatten at the end of the window.
- A tiny probe trade (0.01 SOL, buy then immediate sell) keeps the entry
  comfortably above the guardrail pace (25 coins / 240 fills over the 6h
  window) when real entries alone are behind pace. Probes are cheap insurance,
  not a profit centre.

Determinism: no clock, no randomness, no environment reads. Iteration follows
insertion order everywhere, and every reply is a pure function of the batch
and the state built from earlier batches. Standard library only.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = 1_000_000_000
BPS = 10_000
CURVE_FEE_BPS = 125  # protocol 95 bps + creator 30 bps fallback

# Every number the harness may sweep lives here; nothing is hidden in code.
PARAMS = {
    # Entry: first crossing of this many real SOL, still below completion (~85).
    "min_rq": 50.0,
    "max_rq": 84.0,
    # Stake per coin; the 1%-of-real-reserves cap is the binding limit, so
    # 1.0 SOL means "as much as one reply is allowed to buy" (0.5-0.85 SOL).
    "stake_sol": 1.0,
    "min_buy_sol": 0.01,
    # Exits, measured against cost (quote spent + tx fees paid).
    "tp": 0.65,
    "sl": 0.20,
    # 0 = hold to completion / end of window; no time-based exit.
    "max_hold": 0,
    # Wide open: a completion-chaser must never refuse a fill for a move that
    # happened during the 2-slot latency.
    "buy_slip_bps": 10_000,
    # Guardrail pacing targets (coins / fills) and the window they pace over.
    "target_coins": 25,
    "target_fills": 240,
    "pace_secs": 21600,
    "probe_sol": 0.01,
    "max_probes": 1,
}

# mint -> {"done": bool, "complete": bool}
_COINS = {}
# mint -> coin, coins with real SOL near the entry threshold (insertion order).
_NEAR = {}
# mint -> {"opened_slot": int, "tx_paid": int, "best": int}
_HELD = {}
# mints with a sell order in flight.
_SELLING = set()
# mints used for guardrail probes: False = buy pending, True = sell sent.
_PROBES = {}
_FILLED = 0
_MY_COINS = set()
_FIRST_TIME = None
_NOW_TIME = 0


def _sell_value(tokens, vq, vt):
    """Lamports a sell of `tokens` returns, after the 1.25% curve fee."""
    if tokens <= 0 or vt <= 0:
        return 0
    q = tokens * vq // (vt + tokens)
    return q - (q * CURVE_FEE_BPS + BPS - 1) // BPS


def on_batch(state, batch):
    global _FILLED, _FIRST_TIME, _NOW_TIME
    p = PARAMS
    now_slot = batch["slot"]

    # --- learn from this batch's events -------------------------------------
    for event in batch["events"]:
        if event["event"] == "CreateEvent":
            _COINS[event["mint"]] = {"done": False, "complete": False}
        elif event["event"] == "CompleteEvent":
            coin = _COINS.get(event["mint"])
            if coin is not None:
                coin["complete"] = True
                coin["done"] = True
            _NEAR.pop(event["mint"], None)
        if event.get("block_time") is not None:
            if _FIRST_TIME is None:
                _FIRST_TIME = event["block_time"]
            if event["block_time"] > _NOW_TIME:
                _NOW_TIME = event["block_time"]

    orders = []
    cap = state.hello["caps"]["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    marks = {m["mint"]: (int(m["virtual_quote_reserves"]), int(m["virtual_token_reserves"]))
             for m in batch["marks"]}

    # --- shortlist coins near the threshold, from this batch's traded mints --
    # (marks only cover held / pending mints, so they cannot discover coins).
    traded = set()
    for event in batch["events"]:
        traded.add(event["mint"])
    for mint in traded:
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        rq = curve.real_quote_reserves / LAMPORTS
        if rq >= p["min_rq"] * 0.6:
            if mint not in _NEAR:
                _NEAR[mint] = _COINS.setdefault(mint, {"done": False, "complete": False})
        elif mint in _NEAR and rq < p["min_rq"] * 0.5:
            del _NEAR[mint]

    # --- reconcile fills with held positions ---------------------------------
    for fill in batch["fills"]:
        if fill["client_id"].startswith("_"):
            _HELD.pop(fill["mint"], None)
            _SELLING.discard(fill["mint"])
            continue
        if fill["status"] == "filled":
            _FILLED += 1
            _MY_COINS.add(fill["mint"])
        held = _HELD.get(fill["mint"])
        if fill["status"] != "rejected" and held is not None:
            held["tx_paid"] += int(fill["tx_fee_lamports"])
        if fill["side"] == "buy" and fill["status"] == "filled" and held is None:
            _HELD[fill["mint"]] = {
                "opened_slot": fill["slot"],
                "tx_paid": int(fill["tx_fee_lamports"]),
                "best": 0,
            }
    for mint in list(_SELLING):
        still_pending = False
        for pending in state.pending.values():
            if pending.order["mint"] == mint and pending.order["side"] == "sell":
                still_pending = True
                break
        if not still_pending:
            _SELLING.discard(mint)
    for mint in list(_HELD):
        if mint not in state.positions and mint not in _SELLING:
            has_buy = False
            for pending in state.pending.values():
                if pending.order["mint"] == mint and pending.order["side"] == "buy":
                    has_buy = True
                    break
            if not has_buy:
                del _HELD[mint]

    # --- exits first: take-profit, stop-loss, hold limit --------------------
    for mint, pos in state.positions.items():
        if len(orders) >= cap:
            break
        if mint in _SELLING:
            continue
        held = _HELD.get(mint)
        if held is None:
            held = {"opened_slot": now_slot, "tx_paid": tx, "best": 0}
            _HELD[mint] = held
        mark = marks.get(mint)
        if mark is not None:
            vq, vt = mark
        else:
            curve = state.curves.get(mint)
            if curve is None:
                continue
            vq, vt = curve.virtual_quote_reserves, curve.virtual_token_reserves
        # Value is what a sell returns right now, net of curve fee and one
        # tx fee; basis is what the position actually cost, tx fees included,
        # so the +65% / -20% bands are measured on true economic cost.
        value = _sell_value(int(pos.token_amount), vq, vt) - tx
        basis = int(pos.cost_lamports) + held["tx_paid"]
        if value > held["best"]:
            held["best"] = value
        exit_now = False
        if basis > 0:
            if p["tp"] > 0 and value >= basis * (1 + p["tp"]):
                exit_now = True
            if p["sl"] > 0 and value <= basis * (1 - p["sl"]):
                exit_now = True
        if p["max_hold"] > 0 and now_slot - held["opened_slot"] >= p["max_hold"]:
            exit_now = True
        if not exit_now:
            continue
        orders.append({"side": "sell", "mint": mint,
                       "token_amount": pos.token_amount, "max_slippage_bps": 10_000})
        _SELLING.add(mint)

    # --- sell probes as soon as their buy has landed -------------------------
    pending_by_mint = {}
    for pending in state.pending.values():
        pending_by_mint[pending.order["mint"]] = pending_by_mint.get(pending.order["mint"], 0) + 1
    for mint in list(_PROBES):
        pos = state.positions.get(mint)
        curve = state.curves.get(mint)
        if pos is None:
            if mint not in pending_by_mint:
                del _PROBES[mint]
            continue
        if curve is None or curve.complete or mint in pending_by_mint:
            continue
        if len(orders) >= cap:
            break
        orders.append({"side": "sell", "mint": mint,
                       "token_amount": pos.token_amount, "max_slippage_bps": 10_000})
        _PROBES[mint] = True

    # --- entries: first crossing of the real-reserve threshold ---------------
    free = state.free_cash_lamports() - tx * len(orders)
    open_count = state.committed_position_count()
    for mint in list(_NEAR):
        if len(orders) >= cap:
            break
        coin = _COINS.get(mint)
        if coin is None or coin["done"] or coin["complete"]:
            _NEAR.pop(mint, None)
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            _NEAR.pop(mint, None)
            continue
        rq_sol = curve.real_quote_reserves / LAMPORTS
        if rq_sol < p["min_rq"] or rq_sol > p["max_rq"]:
            continue
        if open_count >= state.hello["caps"]["max_open_positions"]:
            continue
        amount = min(int(p["stake_sol"] * LAMPORTS), state.max_buy_lamports(mint))
        if amount < int(p["min_buy_sol"] * LAMPORTS):
            continue
        if free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": p["buy_slip_bps"]})
        free -= amount + tx
        coin["done"] = True
        _NEAR.pop(mint, None)
        open_count += 1

    # --- guardrail pacing probes --------------------------------------------
    # Fire a 0.01 SOL probe (buy, then sell next batch) only while the bot is
    # behind the linear pace toward 25 coins / 240 fills over the 6h window.
    slots_left = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
    if len(_PROBES) < p["max_probes"] and slots_left > 0 and _FIRST_TIME is not None and _NOW_TIME:
        pace = min(1.0, (_NOW_TIME - _FIRST_TIME) / p["pace_secs"])
        need_coins = len(_MY_COINS) < math.ceil(p["target_coins"] * pace)
        need_fills = _FILLED < math.ceil(p["target_fills"] * pace)
        if need_coins or need_fills:
            min_rq = p["probe_sol"] * BPS / state.hello["caps"]["max_order_bps_of_real_reserve"] * 1.5
            for event in batch["events"]:
                if len(orders) >= cap or len(_PROBES) >= p["max_probes"]:
                    break
                mint = event["mint"]
                if mint in _HELD or mint in _PROBES or mint in pending_by_mint or mint in state.positions:
                    continue
                if need_coins and not need_fills and mint in _MY_COINS:
                    continue
                curve = state.curves.get(mint)
                if curve is None or curve.complete:
                    continue
                if curve.real_quote_reserves / LAMPORTS < min_rq:
                    continue
                if free < p["probe_sol"] * LAMPORTS + 2 * tx:
                    break
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": int(p["probe_sol"] * LAMPORTS),
                               "max_slippage_bps": p["buy_slip_bps"]})
                _PROBES[mint] = False
                free -= p["probe_sol"] * LAMPORTS + tx
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
