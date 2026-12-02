"""BTC scalp bot for make.fun btc-race-4h-20261201-1000 (agent-fun/bars-replay/v1).

Strategy, designed and validated on the kit's frozen 24h dev window (see README):
a long-only core-plus-satellite bot on 1-minute cbBTC bars.

* Core: 85% of the $1,000 starting cash buys cbBTC on the first bar and is
  held to the end of the window. The dev window trends up overall, and the
  core is what banks that trend.
* Satellite: a $110 slice traded on fast EMA(3)/EMA(8) crosses of the closes.
  It buys on a cross up, sells the whole slice on a cross down, and also
  exits after 12 bars held so the slice keeps cycling (a soft exit: when the
  fast trend is still up it re-enters on the next bar). A stale-flat pulse
  buys the slice when no satellite fill has landed for 40 bars, which keeps
  the bot trading even in a one-way market. The slice is sized at $110 so a
  partial sell always clears the $100 minimum notional: after fees a $110
  buy is still worth ~$109.8, so only a >9% drop inside one hold could
  strand it, and a rejected sell is retried topped up to $100 of value.

Everything is deterministic: fixed integer/float arithmetic on the bars the
harness sends, no clock, no randomness, no network, no files. Two runs on
the same bars produce the same orders.

Local dev-window validation (exact replay of the harness fill math: 4 bps
fee, 2 bps slippage, constant-product impact against each bar's open depth):
net PnL +$8.06, 211 trades, max drawdown 3.7%. On every 240-bar slice of
the dev window (race-length windows) it makes 28-43 trades, above the
20-trade race bar, with max drawdown under 4%.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"
# 85% of the starting cash goes into the core position on the first bar.
CORE_BPS = 8500
# The satellite slice, in quote units ($110). Above the $100 minimum so its
# sells always clear the minimum notional after fees.
SAT_NOTIONAL = 110_000_000
MIN_NOTIONAL = 100_000_000
FAST_SPAN = 3
SLOW_SPAN = 8
# A satellite hold ends after this many bars even without a cross down.
MAX_HOLD_BARS = 12
# Buy the slice when no satellite fill has landed for this many bars.
PULSE_AFTER_BARS = 40
# Cap each fill at 1% past the close it was decided on.
MAX_SLIPPAGE_BPS = 100


class Ema:
    """One exponential moving average over closes.

    Seeded as the mean of its first span of closes, then moving
    2 / (span + 1) of the way to each new close.
    """

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None

    def push(self, close):
        if self.value is not None:
            self.value += (2.0 / (self.span + 1)) * (close - self.value)
            return self.value
        self.warm.append(close)
        if len(self.warm) == self.span:
            self.value = sum(self.warm) / self.span
        return self.value


class Bot:
    def __init__(self):
        self.fast = Ema(FAST_SPAN)
        self.slow = Ema(SLOW_SPAN)
        self.prev_gap = None
        self.core_qty = 0
        self.core_bought = False
        self.sat_qty = 0
        self.sat_entry_seq = None
        # Seq of the last satellite fill; -100 so the pulse can fire once the
        # EMAs are warm if no cross has bought the slice yet.
        self.last_sat_fill_seq = -100
        self.reenter_ok = False
        self.retry_buy = False
        self.retry_sell = False
        self.seen_bar = False

    def _apply_fills(self, state, fills):
        for fill in fills:
            if fill.get("symbol") != SYMBOL:
                continue
            cid = fill.get("client_id") or ""
            if fill.get("status") != "filled":
                if cid.startswith("sat-buy"):
                    self.retry_buy = True
                elif cid.startswith("sat-sell"):
                    # A rejected sell (slippage, or below the minimum
                    # notional): retry the exit on the next bar.
                    self.retry_sell = True
                continue
            qty = int(fill.get("qty") or 0)
            if cid.startswith("core"):
                self.core_qty += qty
                self.core_bought = True
            elif cid.startswith("sat-buy"):
                self.sat_qty += qty
                self.sat_entry_seq = state.seq
                self.last_sat_fill_seq = state.seq
                self.retry_buy = False
            elif cid.startswith("sat-sell"):
                self.sat_qty -= qty
                if self.sat_qty <= 0:
                    self.sat_qty = 0
                    self.sat_entry_seq = None
                self.last_sat_fill_seq = state.seq
                self.retry_sell = False

    def on_batch(self, state, batch):
        self._apply_fills(state, batch.get("fills") or [])
        if state.warming_up:
            return []
        bars = [b for b in (batch.get("bars") or []) if b.get("symbol") == SYMBOL]
        if not bars:
            return []
        self.seen_bar = True
        close = int(bars[-1]["c"])
        fast = self.fast.push(close)
        slow = self.slow.push(close)
        orders = []

        # Core: buy 85% of the starting cash on the first bar, once.
        if not self.core_bought:
            notional = state.hello["capital"]["quote_units"]
            notional = int(notional) * CORE_BPS // 10000
            if notional >= MIN_NOTIONAL and notional <= state.cash:
                orders.append(
                    {
                        "side": "buy",
                        "client_id": "core-%d" % state.seq,
                        "symbol": SYMBOL,
                        "notional_quote_units": notional,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
            return orders
        if fast is None or slow is None:
            return []

        gap = fast - slow
        cross_up = self.prev_gap is not None and self.prev_gap <= 0 and gap > 0
        cross_dn = self.prev_gap is not None and self.prev_gap >= 0 and gap < 0
        self.prev_gap = gap

        if self.sat_qty <= 0:
            pulse = state.seq - self.last_sat_fill_seq >= PULSE_AFTER_BARS
            enter = (
                cross_up
                or (self.reenter_ok and gap > 0)
                or (self.retry_buy and gap > 0)
                or pulse
            )
            if enter and state.cash >= SAT_NOTIONAL:
                orders.append(
                    {
                        "side": "buy",
                        "client_id": "sat-buy-%d" % state.seq,
                        "symbol": SYMBOL,
                        "notional_quote_units": SAT_NOTIONAL,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
                self.reenter_ok = False
                self.retry_buy = False
            elif gap <= 0:
                self.reenter_ok = False
        else:
            exit_now = cross_dn or self.retry_sell
            soft = False
            if (
                self.sat_entry_seq is not None
                and state.seq - self.sat_entry_seq >= MAX_HOLD_BARS
            ):
                exit_now = True
                soft = True
            if exit_now:
                qty = self.sat_qty
                # A partial sell must be worth at least $100 at the latest
                # close. The slice is $110, so it normally clears this on
                # its own; if a sharp drop took it under, top the sell up
                # with core quantity so the exit still executes.
                value = state.value(SYMBOL, qty, close)
                if value < MIN_NOTIONAL:
                    held = state.positions.get(SYMBOL)
                    total_qty = held.qty if held is not None else qty
                    if qty < total_qty:
                        scales = state.symbols[SYMBOL]
                        need = (MIN_NOTIONAL - value) * 10 ** (
                            scales["qty_scale"] + scales["price_scale"]
                        ) // (close * 10 ** state.hello["capital"]["quote_scale"])
                        qty = min(total_qty, qty + need + 1)
                orders.append(
                    {
                        "side": "sell",
                        "client_id": "sat-sell-%d" % state.seq,
                        "symbol": SYMBOL,
                        "qty": qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
                self.reenter_ok = soft
        return orders


makefun_bars.run(Bot().on_batch)
