"""Pump.fun 6H Paper Sprint bot — three-mode replay trader.

Self-contained strategy on top of the kit's vendored Python shim
(vendor/makefun_bot.py, the kit's own sdk/python/makefun_bot.py). The grader
runs it as ``python3 -P -s main.py`` with ``PYTHONHASHSEED=0``; it speaks
agent-fun/replay/v2 on stdin/stdout (hello / batch / done, exactly one JSON
reply per batch, echoing the batch seq).

Design (my own): one engine, three entry modes selected by PARAMS["mode"].
All modes share the same exit machinery (asymmetric take-profit / stop /
trailing stop / max hold / creator-sell exit / stale exit) and the same
guardrail pacing probes, so the three candidates differ only in how they
pick coins:

- "sniper": catch a coin in its first slots, but only when the opening tape
  looks clean: the creator bought a little for themselves (skin in the
  game, not a stack waiting to dump), a handful of distinct non-creator
  buyers piled in, the creator has not sold, real SOL sits in a sane
  window, and the price has already risen a little from its create price
  (momentum present, insiders not already front-running it). One fixed
  stake per coin, no adds: every loss stays small and the bot cycles
  through many coins inside the 5-position cap.
- "momentum": only mature coins (past min_age slots) whose recent tape
  shows accelerating buy pressure — net SOL flowing in, several distinct
  buyers, price up and sitting near its window high, newer-half inflow
  beating the older half. First buy small, then pyramid into strength
  only, up to a max stake per coin.
- "reversion": buy the dip — a coin 25-45% below its recent high while
  buyers are still stepping in (last trades mostly buys, most recent a
  buy). Small tranches, add while the dip holds, sell on a partial
  rebound, a stop, or staleness.

Exits: sell the whole position at +TP over cost, cut at -SL, trail once
up by the arm, never hold past max_hold slots, exit at once when the
creator sells, exit when a coin goes stale. Guardrails: at least 20 coins
must complete a >= 0.01 SOL round trip and max drawdown must stay <= 50%;
when filled-order / coin counts lag their pace over the 6h window, open a
tiny 0.01 SOL probe round trip on a liquid coin and sell it as soon as the
buy lands.

Tuning (kit grade-local, dev window; sniper mode is the submitted one):
- A1 sniper-tight (0.05 SOL, TP +12% / SL -5%, hold 45): -0.123 SOL.
- A2 sniper (0.10 SOL, TP +30% / SL -7%, hold 50): -0.105 SOL.
- A3 fast scalp (0.05 SOL, TP +15% / SL -5%, hold 20): -0.078 SOL, win rate 6.7%.
- A4 sniper (0.10 SOL, TP +25% / SL -8%, hold 60): -0.044 SOL, 134 round
  trips, 125 coins, max drawdown 1.1%, win rate 15.7% — best, submitted.
- A5 sniper (TP +20% / SL -7%, hold 90): -0.061 SOL — a lower TP cuts the
  runners short, so A4's +25% stays.
- B momentum (pyramid to 0.6 SOL, trailing stops): -4.38 SOL, max
  drawdown 56.7% (fails the 50% guardrail).
- C reversion (dip-buy 25-45% off the high, tranches to 0.6 SOL): -2.39 SOL.
The dev window is a small sample and every candidate loses a little on it:
pump.fun coins mostly dump, the edge is cutting fast and banking the few
quick spikes; A4 loses the least while clearing the guardrails by a wide
margin (125 coins vs 20 required, 1.1% drawdown vs 50% allowed).

Hard limits respected: 10 SOL capital, max 5 open positions, max 16
orders per batch, no shorts, no leverage, min buy 0.01 SOL, buys capped
at 1% of a curve's real SOL reserve. Deterministic: no clock, no random,
no I/O besides the protocol stream; dicts are iterated in insertion order
only, and position iteration is sorted by mint.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAMPORTS_PER_SOL = 1_000_000_000
BPS = 10_000
# Curve fee taken on sells (protocol 95 bps + creator 30 bps).
CURVE_FEE_BPS = 125

# ---------------------------------------------------------------------------
# Parameters. "mode" picks the entry mode; the other two dicts stay as
# documented alternates. Sniper with the A4 set below is the submitted one.
# ---------------------------------------------------------------------------
PARAMS = {
    "mode": "sniper",
    "sniper": {
        "max_age": 3,
        "min_dev_buy": 50_000_000,       # 0.05 SOL creator buy: skin in the game
        "max_dev_buy": 2_500_000_000,    # 2.5 SOL: bigger is a stack waiting to dump
        "min_buyers": 2,
        "max_buyers": 3,
        "min_runup_bps": 10_500,         # +5% from create price
        "max_runup_bps": 15_000,         # +50%: more is insiders front-running
        "min_real_sol": 300_000_000,
        "max_real_sol": 30_000_000_000,
        "stake": 100_000_000,            # 0.10 SOL per coin
        "tp_bps": 2500,                  # take profit +25%
        "sl_bps": 800,                   # cut at -8%
        "trail_arm_bps": 1000,
        "trail_bps": 2000,
        "max_hold": 60,
        "stale_slots": 300,
        "buy_slip_bps": 10_000,
    },
    "momentum": {
        "window": 40,
        "min_net_sol": 500_000_000,      # 0.5 SOL net inflow over the window
        "min_buys": 3,
        "min_buyers": 4,
        "min_up": 0.03,
        "max_up": 1.0,
        "near_high": 0.90,
        "accel": 0.5,                    # newer-half inflow >= 0.5x older-half
        "min_age": 200,
        "min_rq": 1_000_000_000,
        "max_rq": 80_000_000_000,
        "initial": 50_000_000,
        "add": 150_000_000,
        "max_stake": 600_000_000,
        "sl_bps": 1500,                  # stop -15%
        "tp_bps": 10000,                 # safety take-profit +100% (trailing does the work)
        "trail_arm_bps": 1000,
        "trail_bps": 2000,
        "max_hold": 900,
        "cooldown": 100,
        "max_entries": 2,
        "min_buy": 10_000_000,
        "buy_slip_bps": 1500,
    },
    "reversion": {
        "high_window": 2000,
        "dd_min": 0.25,
        "dd_max": 0.45,
        "min_real_sol": 3_000_000_000,
        "flow_trades": 6,
        "min_buys": 3,
        "last_buy": True,
        "min_net": 0,
        "tranche": 150_000_000,
        "max_pos": 600_000_000,
        "min_buy": 10_000_000,
        "add_band": 0.05,
        "tp_bps": 1500,                  # take profit +15%
        "sl_bps": 800,                   # cut at -8%
        "trail_arm_bps": 1000,
        "trail_bps": 1500,
        "max_hold": 500,
        "cooldown": 200,
        "max_entries": 2,
        "buy_slip_bps": 500,
    },
    # Guardrail pacing (shared by all modes).
    "target_coins": 30,
    "target_fills": 100,
    "pace_secs": 21_600,
    "probe_sol": 10_000_000,             # 0.01 SOL probe round trips
    "max_probes": 1,
}


class Coin:
    __slots__ = ("mint", "create_slot", "creator", "vq0", "vt0", "dev_buy",
                 "trades", "buyers", "dev_sold", "last_trade_slot", "ticks",
                 "buys_sent", "entries", "last_exit_slot", "done", "complete",
                 "committed")

    def __init__(self, mint, create_slot, creator, vq0, vt0):
        self.mint = mint
        self.create_slot = create_slot
        self.creator = creator
        self.vq0 = vq0
        self.vt0 = vt0
        self.dev_buy = 0
        self.trades = 0
        self.buyers = set()
        self.dev_sold = False
        self.last_trade_slot = create_slot
        self.ticks = []  # (slot, price, real_sol, is_buy, sol, user)
        self.buys_sent = 0
        self.entries = 0
        self.last_exit_slot = -10 ** 12
        self.done = False
        self.complete = False
        self.committed = 0


class Held:
    __slots__ = ("opened_slot", "tx_paid", "best", "dev_sold_at_open",
                 "invested", "last_add_price", "entry_price")

    def __init__(self, opened_slot, tx_paid, dev_sold_at_open):
        self.opened_slot = opened_slot
        self.tx_paid = tx_paid
        self.best = 0
        self.dev_sold_at_open = dev_sold_at_open
        self.invested = 0
        self.last_add_price = 0.0
        self.entry_price = 0.0


_coins = {}           # mint -> Coin, insertion order
_held = {}            # mint -> Held
_selling = set()      # mints with a sell in flight (membership only)
_probes = {}          # mint -> True once its probe sell is in flight
_filled = 0           # my filled (non-harness) orders
_my_coins = set()     # mints I have a fill on (membership / count only)
_first_time = None
_now_time = 0


def _sell_value(tokens, vq, vt):
    """What selling `tokens` against (vq, vt) would pay after curve fees."""
    if tokens <= 0 or vt <= 0:
        return 0
    q = (tokens * vq) // (vt + tokens)
    return q - (q * CURVE_FEE_BPS + BPS - 1) // BPS


def _has_pending(state, mint, side):
    for po in state.pending.values():
        if po.order["mint"] == mint and po.order["side"] == side:
            return True
    return False


def _price(vq, vt):
    return vq / vt if vt > 0 else 0.0


def _tape_flow(ticks, now, window):
    """Net SOL (buys minus sells) and buy count over the last `window` slots."""
    net = 0
    buys = 0
    for (slot, _price, _rq, is_buy, sol, _user) in ticks:
        if slot <= now - window:
            continue
        if is_buy:
            net += sol
            buys += 1
        else:
            net -= sol
    return net, buys


def _momentum_signal(c, now, rq):
    """True when the coin's recent tape shows accelerating buy pressure."""
    p = PARAMS["momentum"]
    if rq < p["min_rq"] or rq > p["max_rq"]:
        return False
    if c.create_slot is None or now - c.create_slot < p["min_age"]:
        return False
    window = p["window"]
    mid = now - window // 2
    net_old = 0
    net_new = 0
    buy_sol = 0
    sell_sol = 0
    buys = 0
    buyers = set()
    start_price = -1.0
    high = 0.0
    last = 0.0
    for (slot, price, _rq, is_buy, sol, user) in c.ticks:
        if slot <= now - window:
            start_price = price
            continue
        if start_price < 0:
            start_price = price
        signed = sol if is_buy else -sol
        if slot <= mid:
            net_old += signed
        else:
            net_new += signed
        if is_buy:
            buy_sol += sol
            buys += 1
            buyers.add(user)
        else:
            sell_sol += sol
        if price > high:
            high = price
        last = price
    if buys < p["min_buys"] or len(buyers) < p["min_buyers"]:
        return False
    if buy_sol - sell_sol < p["min_net_sol"]:
        return False
    if start_price <= 0:
        return False
    up = last / start_price - 1.0
    if up < p["min_up"] or up > p["max_up"]:
        return False
    if last < high * p["near_high"]:
        return False
    if net_new <= 0 or net_new < p["accel"] * net_old:
        return False
    return True


def _reversion_signal(c, now):
    """True when the coin sits in a dip below its recent high with buyers stepping in."""
    p = PARAMS["reversion"]
    ticks = c.ticks
    if len(ticks) < p["flow_trades"]:
        return False, 0.0, 0.0
    last = ticks[-1]
    if last[2] < p["min_real_sol"]:
        return False, 0.0, 0.0
    hi = 0.0
    for (slot, price, _rq, _b, _s, _u) in ticks:
        if now - slot > p["high_window"]:
            continue
        if price > hi:
            hi = price
    if hi <= 0:
        return False, 0.0, 0.0
    dd = 1.0 - last[1] / hi
    if dd < p["dd_min"] or dd > p["dd_max"]:
        return False, 0.0, 0.0
    buys = 0
    net = 0
    for (_slot, _pr, _rq, is_buy, sol, _u) in ticks[-p["flow_trades"]:]:
        if is_buy:
            buys += 1
            net += sol
        else:
            net -= sol
    if buys < p["min_buys"] or net < p["min_net"]:
        return False, 0.0, 0.0
    if p["last_buy"] and not last[3]:
        return False, 0.0, 0.0
    return True, last[1], hi


def on_batch(state, batch):
    global _first_time, _now_time, _filled
    slot = batch["slot"]
    mode = PARAMS["mode"]
    p = PARAMS[mode]
    tx = state.tx_fee_lamports()
    cap = state.hello["caps"]["max_orders_per_batch"]
    orders = []

    # --- fold the batch's events into the coin book -----------------------
    touched = []
    for e in batch["events"]:
        if e.get("block_time") is not None:
            if _first_time is None:
                _first_time = e["block_time"]
            if e["block_time"] > _now_time:
                _now_time = e["block_time"]
        kind = e["event"]
        if kind == "CreateEvent":
            _coins[e["mint"]] = Coin(
                e["mint"], e["slot"], e["creator"],
                int(e["virtual_quote_reserves"]), int(e["virtual_token_reserves"]))
            if e["mint"] not in touched:
                touched.append(e["mint"])
        elif kind == "TradeEvent":
            c = _coins.get(e["mint"])
            if c is None:
                continue
            sol = int(e["sol_amount"])
            c.trades += 1
            c.last_trade_slot = e["slot"]
            is_dev = e["user"] == c.creator
            if e["is_buy"]:
                if is_dev and e["slot"] == c.create_slot:
                    c.dev_buy += sol
                elif not is_dev:
                    c.buyers.add(e["user"])
            elif is_dev:
                c.dev_sold = True
            vt = int(e["virtual_token_reserves"])
            vq = int(e["virtual_quote_reserves"])
            c.ticks.append((e["slot"], _price(vq, vt),
                            int(e["real_quote_reserves"]), e["is_buy"], sol,
                            e["user"]))
            if len(c.ticks) > 600:
                del c.ticks[:len(c.ticks) - 600]
            if e["mint"] not in touched:
                touched.append(e["mint"])
        else:  # CompleteEvent
            c = _coins.get(e["mint"])
            if c is not None:
                c.complete = True
                c.done = True

    # --- fold fills: track my own fills and open/close held positions ----
    for f in batch["fills"]:
        if str(f.get("client_id", "")).startswith("_"):
            _held.pop(f["mint"], None)
            _selling.discard(f["mint"])
            continue
        if f.get("status") == "filled":
            _filled += 1
            _my_coins.add(f["mint"])
        h = _held.get(f["mint"])
        if h is not None and f.get("status") != "rejected":
            h.tx_paid += int(f["tx_fee_lamports"])
        if f.get("side") == "buy" and f.get("status") == "filled" and h is None:
            c = _coins.get(f["mint"])
            _held[f["mint"]] = Held(f["slot"], int(f["tx_fee_lamports"]),
                                    c.dev_sold if c is not None else False)
    for mint in list(_selling):
        if not _has_pending(state, mint, "sell"):
            _selling.discard(mint)
    for mint in list(_held):
        if (mint not in state.positions and mint not in _selling
                and not _has_pending(state, mint, "buy")):
            del _held[mint]

    marks = {m["mint"]: m for m in batch["marks"]}

    # --- exits first, positions in sorted mint order (deterministic) ------
    for mint in sorted(state.positions):
        if len(orders) >= cap:
            break
        if mint in _selling:
            continue
        pos = state.positions[mint]
        c = _coins.get(mint)
        h = _held.get(mint)
        if h is None:
            h = Held(state.slot, tx, c.dev_sold if c is not None else False)
            _held[mint] = h
        mk = marks.get(mint)
        if mk is not None:
            vq = int(mk["virtual_quote_reserves"])
            vt = int(mk["virtual_token_reserves"])
        else:
            curve = state.curves.get(mint)
            if curve is None:
                continue
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
        value = _sell_value(int(pos.token_amount), vq, vt) - tx
        basis = int(pos.cost_lamports) + h.tx_paid
        if value > h.best:
            h.best = value
        exit_now = False
        if basis > 0:
            if value * BPS >= basis * (BPS + p["tp_bps"]):
                exit_now = True
            elif value * BPS <= basis * (BPS - p["sl_bps"]):
                exit_now = True
            elif (h.best * BPS >= basis * (BPS + p["trail_arm_bps"])
                    and value * BPS <= h.best * (BPS - p["trail_bps"])):
                exit_now = True
        if not exit_now and slot - h.opened_slot >= p["max_hold"]:
            exit_now = True
        if not exit_now and c is not None:
            if c.dev_sold and not h.dev_sold_at_open:
                exit_now = True
            elif slot - c.last_trade_slot >= p.get("stale_slots", 10 ** 9):
                exit_now = True
        if not exit_now:
            continue
        orders.append({"side": "sell", "mint": mint,
                       "token_amount": pos.token_amount,
                       "max_slippage_bps": 10_000})
        _selling.add(mint)
        if c is not None:
            c.done = True
            c.last_exit_slot = slot
            c.committed = 0

    # --- probe round trips: sell the probe as soon as its buy lands ------
    for mint in list(_probes):
        pos = state.positions.get(mint)
        curve = state.curves.get(mint)
        if pos is None:
            if not any(po.order["mint"] == mint for po in state.pending.values()):
                del _probes[mint]
            continue
        if curve is None or curve.complete or _has_pending(state, mint, "sell"):
            continue
        if len(orders) >= cap:
            break
        orders.append({"side": "sell", "mint": mint,
                       "token_amount": pos.token_amount,
                       "max_slippage_bps": 10_000})
        _probes[mint] = True

    # --- entries and adds --------------------------------------------------
    free = state.free_cash_lamports() - tx * len(orders)
    open_count = state.committed_position_count()

    if mode == "sniper":
        for c in _coins.values():
            if len(orders) >= cap:
                break
            if c.done or c.complete or c.buys_sent > 0:
                continue
            age = slot - c.create_slot
            if age > p["max_age"]:
                c.done = True
                continue
            if open_count >= state.hello["caps"]["max_open_positions"]:
                continue
            curve = state.curves.get(c.mint)
            if curve is None or curve.complete:
                continue
            rq = curve.real_quote_reserves
            if rq < p["min_real_sol"] or rq > p["max_real_sol"]:
                continue
            if c.dev_buy < p["min_dev_buy"] or c.dev_buy > p["max_dev_buy"]:
                continue
            if len(c.buyers) < p["min_buyers"] or len(c.buyers) > p["max_buyers"]:
                continue
            if c.dev_sold:
                c.done = True
                continue
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
            if vt <= 0 or c.vt0 <= 0:
                continue
            runup_bps = (vq * c.vt0 * BPS) // (vt * c.vq0)
            if runup_bps < p["min_runup_bps"] or runup_bps > p["max_runup_bps"]:
                continue
            max_buy = state.max_buy_lamports(c.mint) * 97 // 100
            amount = p["stake"] if p["stake"] < max_buy else max_buy
            if amount < PARAMS["probe_sol"]:
                continue
            if free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": c.mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": p["buy_slip_bps"]})
            free -= amount + tx
            c.buys_sent += 1
            open_count += 1
    else:
        for mint in touched:
            if len(orders) >= cap:
                break
            c = _coins.get(mint)
            if c is None or c.done or c.complete:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if _has_pending(state, mint, "buy") or mint in _probes:
                continue
            h = _held.get(mint)
            pos = state.positions.get(mint)
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
            price = _price(vq, vt)
            rq = curve.real_quote_reserves
            if h is not None and pos is not None:
                # Add-on: momentum pyramids into strength; reversion adds
                # while the dip holds near the first entry price.
                if mode == "momentum":
                    if h.invested >= p["max_stake"] - PARAMS["probe_sol"]:
                        continue
                    if price < h.last_add_price:
                        continue
                    if _tape_flow(c.ticks, slot, p["window"])[0] < 0:
                        continue
                    want = p["add"]
                    if want > p["max_stake"] - h.invested:
                        want = p["max_stake"] - h.invested
                else:
                    if c.committed >= p["max_pos"]:
                        continue
                    if h.entry_price > 0 and abs(price / h.entry_price - 1) > p["add_band"]:
                        continue
                    want = p["tranche"]
                    if want > p["max_pos"] - c.committed:
                        want = p["max_pos"] - c.committed
                max_buy = state.max_buy_lamports(mint) * 97 // 100
                amount = want if want < max_buy else max_buy
                if amount < p["min_buy"]:
                    continue
                if free < amount + tx:
                    continue
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": amount,
                               "max_slippage_bps": p["buy_slip_bps"]})
                free -= amount + tx
                h.invested += amount
                h.last_add_price = price
                c.committed += amount
                continue
            # New entry.
            if pos is not None or mint in _held:
                continue
            if open_count >= state.hello["caps"]["max_open_positions"]:
                continue
            if slot - c.last_exit_slot < p["cooldown"]:
                continue
            if c.entries >= p["max_entries"]:
                continue
            if mode == "momentum":
                if not _momentum_signal(c, slot, rq):
                    continue
                want = p["initial"]
            else:
                ok, entry_price, _hi = _reversion_signal(c, slot)
                if not ok:
                    continue
                want = p["tranche"]
            max_buy = state.max_buy_lamports(mint) * 97 // 100
            amount = want if want < max_buy else max_buy
            if amount < p["min_buy"]:
                continue
            if free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": p["buy_slip_bps"]})
            free -= amount + tx
            c.entries += 1
            c.committed += amount
            open_count += 1
            h2 = _held.get(mint)
            if h2 is None:
                h2 = Held(slot, tx, c.dev_sold)
                _held[mint] = h2
            h2.invested = amount
            h2.last_add_price = price
            h2.entry_price = price

    # --- guardrail pacing: probe when fills/coins lag the pace -----------
    if (len(_probes) < PARAMS["max_probes"]
            and open_count < state.hello["caps"]["max_open_positions"]
            and _first_time is not None):
        elapsed = _now_time - _first_time
        if elapsed < 0:
            elapsed = 0
        if elapsed > PARAMS["pace_secs"]:
            elapsed = PARAMS["pace_secs"]
        due_coins = (PARAMS["target_coins"] * elapsed) // PARAMS["pace_secs"]
        due_fills = (PARAMS["target_fills"] * elapsed) // PARAMS["pace_secs"]
        if len(_my_coins) < due_coins or _filled < due_fills:
            min_rq = PARAMS["probe_sol"] * BPS // state.hello["caps"]["max_order_bps_of_real_reserve"]
            for e in batch["events"]:
                if len(orders) >= cap or len(_probes) >= PARAMS["max_probes"]:
                    break
                mint = e["mint"]
                if mint in _held or mint in _probes or mint in state.positions:
                    continue
                if _has_pending(state, mint, "buy"):
                    continue
                curve = state.curves.get(mint)
                if curve is None or curve.complete:
                    continue
                if curve.real_quote_reserves < min_rq * 3 // 2:
                    continue
                if free < PARAMS["probe_sol"] + 2 * tx:
                    break
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": PARAMS["probe_sol"],
                               "max_slippage_bps": 10_000})
                _probes[mint] = False
                free -= PARAMS["probe_sol"] + tx
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
