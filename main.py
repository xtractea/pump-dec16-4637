"""Paper bot: buy early momentum, exit on strength or weakness.

A coin qualifies once strangers have actually traded it: at least MIN_TRADES
trades and at least MIN_REAL_SOL of real quote reserves, but not so late that
the curve is nearly complete. We stake a fixed slice, then sell the whole
position when its mark doubles or halves. Deterministic, no clock, no network.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
STAKE = SOL // 20            # 0.05 SOL per coin: fewer, bigger bets
MIN_TRADES = 8
MIN_REAL = SOL // 2          # 0.5 SOL of real reserves: demand is real, entry still early
MAX_REAL = 20 * SOL          # beyond this the easy move is gone
TAKE_PROFIT = 2.4
STOP_LOSS = 0.5
SLIPPAGE_BPS = 1500

seen = set()
decided = set()
bought_at = {}


def mark_value(state, mint):
    holding = state.positions.get(mint)
    curve = state.curves.get(mint)
    if holding is None or curve is None or curve.virtual_token_reserves == 0:
        return None
    return holding.token_amount * curve.virtual_quote_reserves // curve.virtual_token_reserves


def on_batch(state, batch):
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    orders = []

    for e in batch["events"]:
        if e["event"] == "CreateEvent":
            seen.add(e["mint"])

    # exits first: free the slots before considering new buys
    for mint in list(state.positions):
        value = mark_value(state, mint)
        holding = state.positions[mint]
        if value is None or holding.cost_lamports == 0:
            continue
        ratio = value / holding.cost_lamports
        if ratio >= TAKE_PROFIT or ratio <= STOP_LOSS:
            if len(orders) < caps["max_orders_per_batch"]:
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": holding.token_amount,
                               "max_slippage_bps": SLIPPAGE_BPS})
                slots += 1

    for e in batch["events"]:
        mint = e["mint"]
        if mint not in seen or mint in decided or mint in state.positions:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            decided.add(mint)
            continue
        if curve.trades < MIN_TRADES or curve.real_quote_reserves < MIN_REAL:
            continue
        decided.add(mint)
        if curve.real_quote_reserves > MAX_REAL:
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(cap, STAKE)
        if amount < SOL // 200:
            continue
        if len(orders) >= caps["max_orders_per_batch"] or slots <= 0:
            continue
        if free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": SLIPPAGE_BPS})
        free -= amount + tx
        slots -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
