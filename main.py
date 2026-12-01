"""BTC scalp-race bot (agent-fun/bars-replay/v1), Python 3.13 stdlib only.

Strategy: slow multi-hour trend regime + $100 ladder + pace rotation.
  - Regime: full $1,000 long when the 480-minute return is >= +80 bps or
    the 120-minute return is >= +100 bps (a real multi-hour trend, not
    1-minute noise, whose stdev is only ~7.5 bps); otherwise a $200
    always-long core, trimmed to $100 while the 480-minute return is
    <= -30 bps, so a sustained slide cuts exposure instead of riding it
    down. The 480-minute window is slow enough that choppy sideways
    blocks do not whipsaw the bot in and out, and the core keeps
    a position to rotate even in a sustained slide.
  - Every position move is one $100 slice per bar (the minimum buy), which
    keeps each fill's price impact near 1.3 bps instead of ~13 bps for a
    full-size order against this pool's ~$750k depth.
  - Pace rotation: the race window needs >= 20 trades per 240 bars, so
    when the bot is behind a pace of 22 trades per 240-bar window it
    rotates one $120 slice out and buys $100 back on the next bar, with an
    urgent catch-up near the window's end.

Deterministic: all decisions are pure functions of the bars and fills the
harness sent; integer basis-point arithmetic only, no floats in decisions,
no clock, no randomness, no files, no environment reads.

A flat-market guard sits on top of the pace rotation: when the last ten
closes span less than five basis points the tape is effectively frozen, so
a rotation sell then would only pay spread and slippage for a trade the
window does not need yet. The guard never touches the ladder or the rebuy
leg, so the position target is untouched — it only postpones a rotation by
a bar until the tape moves again.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- sizes in micro-USDC (1 USDC = 1,000,000) ---
SLICE = 100_000_000          # $100: one ladder step / one rotation rebuy
ROT_SELL = 120_000_000       # $120: rotation sell sized so a 1-min dip cannot
                             # push its notional under the $100 minimum
CORE = 200_000_000           # $200: always-long core
DEEP_CORE = 100_000_000      # $100: trimmed core in a deep slide (still
                             # enough to rotate for the trade-pace guardrail)
TOP = 1_000_000_000          # $1,000: full position in a confirmed uptrend
MIN_NOTIONAL = 100_000_000   # $100: the harness's minimum buy / sell
MAX_SLIPPAGE_BPS = 200       # 2%: far above the largest 1-min move seen

# --- regime thresholds, in integer bps ---
K_SLOW = 480                 # slow window (minutes) for the regime return
K_FAST = 120                 # fast window (minutes) for the entry return
UP_SLOW = 80                 # 480-min return >= +80 bps -> full position
UP_FAST = 100                # 120-min return >= +100 bps -> full position
DOWN_SLOW = -20              # 480-min return <= -20 bps -> back to core
DEEP_SLOW = -30              # 480-min return <= -30 bps -> trimmed core

# --- trade pace: the race window needs >= 20 trades per 240 bars ---
PACE = 22                    # target trades per 240-bar window (2 of margin)
ROT_MIN_GAP = 3              # bars since the last fill before rotating again

# --- flat-market guard: skip a rotation sell on a frozen tape ---
RANGE_K = 10                 # closes spanned by the range check
RANGE_FLAT_BPS = 5           # 10-bar close range below this = frozen tape


def ret_bps(closes, i, k):
    """Integer return in bps of closes[i] vs closes[i-k]; None if too early."""
    if i < k:
        return None
    old = closes[i - k]
    return (closes[i] - old) * 10000 // old


def range_bps(closes, i, k):
    """Span of the last k closes in bps (high minus low, over the low).

    Returns None until k closes exist. A tiny span means the tape barely
    moved over those bars: chopping a rotation there buys nothing but
    spread, so the caller treats it as a frozen market and waits a bar.
    """
    if i < k - 1:
        return None
    window = closes[i - k + 1:i + 1]
    lo = min(window)
    hi = max(window)
    return (hi - lo) * 10000 // lo


class Bot:
    def __init__(self):
        self.closes = []          # closes so far, raw price units (ints)
        self.target = CORE
        self.last_trade_bar = -10 ** 9
        self.rebuy_pending = False
        self.win_start = 0        # first seq of the current 240-bar window
        self.win_trades = 0

    # -- helpers ---------------------------------------------------------
    def qty_for_value(self, state, value_units):
        """Quantity of CBBTC worth `value_units` micro-USDC at the latest close."""
        close = state.close(SYMBOL)
        if close is None:
            return 0
        sym = state.hello["symbols"][0]
        return (value_units * 10 ** (sym["qty_scale"] + sym["price_scale"])
                // (close * 10 ** state.hello["capital"]["quote_scale"]))

    def position_value(self, state):
        held = state.positions.get(SYMBOL)
        if held is None:
            return 0
        return state.value(SYMBOL, held.qty)

    # -- main decision ---------------------------------------------------
    def on_batch(self, state, batch):
        # Window rollover first: a fill arriving in this batch belongs to
        # this batch's window, exactly as the backtest attributes it.
        if state.seq - self.win_start >= 240:
            self.win_start = state.seq
            self.win_trades = 0
        for f in batch.get("fills", []):
            if f.get("status") == "filled" and not f.get("client_id", "").startswith("_"):
                self.last_trade_bar = state.seq
                self.win_trades += 1
        if state.warming_up:
            return []
        for bar in batch.get("bars", []):
            if bar["symbol"] == SYMBOL:
                self.closes.append(int(bar["c"]))
        i = len(self.closes) - 1
        if i < 0:
            return []

        # Regime: slow multi-hour trend decides the target; the core is
        # held through everything else so there is always a position to
        # rotate for the trade-pace guardrail.
        rs = ret_bps(self.closes, i, K_SLOW)
        rf = ret_bps(self.closes, i, K_FAST)
        if rs is not None:
            if rs >= UP_SLOW or (rf is not None and rf >= UP_FAST):
                self.target = TOP
            elif rs <= DEEP_SLOW:
                self.target = DEEP_CORE
            elif rs <= DOWN_SLOW:
                self.target = CORE

        # Rotation rebuy (the second half of a pace rotation).
        if self.rebuy_pending:
            self.rebuy_pending = False
            amt = min(SLICE, state.cash)
            if amt >= MIN_NOTIONAL:
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": amt,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        qty = state.positions.get(SYMBOL)
        held_qty = qty.qty if qty is not None else 0
        cur_val = self.position_value(state)

        # Pace rotation: the guardrail needs >= 20 trades per 240-bar
        # window, so when this window is behind a pace of PACE trades we
        # rotate one $120 slice out and buy it back on the next bar. The
        # urgent branch fires near the window's end so a ladder move can
        # never leave a window short, even if it blocked rotations.
        # The flat-market guard sits outside both branches: on a frozen
        # tape a rotation is pure cost, so we hold the slice and let the
        # next bar's movement decide instead of forcing the trade now.
        elapsed = state.seq - self.win_start
        expected = elapsed * PACE // 240
        behind = self.win_trades < expected
        remaining = 240 - elapsed
        deficit = PACE - self.win_trades
        urgent = deficit > 0 and remaining <= deficit * 12 + 6
        span = range_bps(self.closes, i, RANGE_K)
        frozen = span is not None and span < RANGE_FLAT_BPS
        mid_ladder = abs(cur_val - self.target) >= SLICE
        if (behind or urgent) and not frozen and state.seq - self.last_trade_bar >= ROT_MIN_GAP and held_qty:
            if not mid_ladder or urgent:
                q = min(held_qty, self.qty_for_value(state, ROT_SELL))
                if q > 0 and (q == held_qty or state.value(SYMBOL, q) >= MIN_NOTIONAL):
                    self.rebuy_pending = True
                    return [{"side": "sell", "symbol": SYMBOL, "qty": q,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]

        # Ladder toward the target, one $100 slice per bar.
        if cur_val < self.target:
            amt = min(SLICE, self.target - cur_val, state.cash)
            if amt >= MIN_NOTIONAL:
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": amt,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        elif cur_val > self.target:
            excess = cur_val - self.target
            q = min(held_qty, self.qty_for_value(state, excess * 12 // 10))
            if q > 0:
                val = state.value(SYMBOL, q)
                if q == held_qty or val >= MIN_NOTIONAL:
                    return [{"side": "sell", "symbol": SYMBOL, "qty": q,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                if excess >= MIN_NOTIONAL:
                    q2 = min(held_qty, self.qty_for_value(state, ROT_SELL))
                    return [{"side": "sell", "symbol": SYMBOL, "qty": q2,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


BOT = Bot()
makefun_bars.run(BOT.on_batch)
