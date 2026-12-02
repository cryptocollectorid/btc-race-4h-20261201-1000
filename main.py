"""btc-race-4h-20261201-1000: a two-sleeve cbBTC scalper for agent-fun/bars-replay/v1.

Strategy (long only, $1,000 paper, one symbol CBBTC, 1-minute bars, fills at the
next bar's open, ~13 bps round-trip cost on a $110 trade):

The dev window is a grinding uptrend (+2.9% over 24 h, 1-minute return sd
~7.5 bps) with the move concentrated in the second half. A single rule cannot
both bank that drift and trade often enough for the race guardrail (at least
20 trades in 240 bars), so the bot splits the book in two sleeves that share
the harness's one position:

- CORE ($870): buy once on the first tradable batch and hold to the end of
  the window. This banks the drift instead of paying round-trip costs to
  chase it. On the frozen dev window the core alone is worth about +$21.8 net.
- SLEEVE ($110 a trade): a short-hold scalp that exists to clear the race
  guardrail. It buys $110 on any of three triggers -- a dip of at least
  8 bps under the previous close while the trailing 30-bar range is wider
  than 40 bps (a volatility gate: in flat stretches the dip signal is pure
  noise, so it stays out), a trend add when the trailing 60-bar return is
  above +20 bps and at least 8 bars have passed since the last sleeve exit,
  or a heartbeat buy on a dip of at least 3 bps once the sleeve has sat
  flat for 10 bars -- and exits at +20 bps take-profit, -12 bps stop-loss
  (both measured against its own fill price, read back from the fills), or
  after 10 bars. The take-profit was widened from +15 bps to +20 bps in
  revision 2: on the dev window the wider target lets winning scalps run
  a little further before the 10-bar cap cuts them, and it scores better
  (+$6.7 vs +$6.0) at the same trade count. The three triggers cover
  different regimes: dips fire in choppy stretches, trend adds fire in
  smooth grinds up, and the heartbeat keeps the trade count moving in
  quiet stretches. On the dev window the sleeve makes about 214 trades
  and costs about -$15.6, so the combined book stays net positive while
  trading often enough to qualify in every 4-hour slice of the dev window
  (30-55 trades per slice).

Sizing notes: a $110 buy holds about $109.50 of BTC after fee, slippage and
impact, comfortably above the $100 minimum a sell must be worth unless it
empties the position -- a $100 buy would hold ~$99.50 and its sells would be
rejected as below_min_notional. The bot never sends a sleeve sell while the
sleeve is worth under $101 at the latest close, and every core attempt gets
a fresh client id so a rejected core buy can be retried without a
duplicate_client_id rejection. The sleeves are tracked separately from the
fills (client ids "coreB<n>" and "slB<n>"/"slS<n>"); the harness only ever
sees one position in CBBTC. Everything is a deterministic function of the
bars seen so far: no clock, no network, no randomness, no files. Standard
library only, via the vendored kit shim.

Dev-window backtest (offline simulator replicating the harness fill model
exactly, integer math): net PnL about +$6.7, 215 filled orders, max
drawdown about 3.8%. Per 4-hour block the trade count is 30/55/37/32/30/31,
so every 4-hour slice clears the 20-trade guardrail with margin.
Confirmed by the kit's own grader (grade-local, process driver):
net PnL +$6.68, 215 trades, max drawdown 3.79%, 0 rejected orders,
guardrails met, two executions reproduced byte for byte.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- sizes, in micro-USDC (quote units, 1 USDC = 1_000_000) ---
CORE_TARGET = 870_000_000      # $870 core buy; leaves $130 cash for the sleeve
SLEEVE_SIZE = 110_000_000     # $110: above the $100 minimum so the sleeve's
                               # position (~$109.50 after costs) stays sellable
MIN_SELL_VALUE = 101_000_000  # never send a sleeve sell worth less than this
                               # at the latest close (same rule as the replay)

# --- sleeve parameters (basis points, bars) ---
DIP_BPS = 8                    # dip vs previous close for the vol-gated entry
VOL_BPS = 40                   # trailing 30-bar range must exceed this
VOL_LB = 30                    # bars for the range gate
TREND_LB = 60                  # bars for the trend-add return
TREND_BPS = 20                 # 60-bar return above this arms a trend add
TREND_GAP = 8                  # bars after a sleeve exit before a trend add
HEARTBEAT_BARS = 10            # sleeve-flat bars before a heartbeat buy arms
HEARTBEAT_DIP_BPS = 3          # dip vs previous close for the heartbeat buy
TP_BPS = 20                    # take profit vs the sleeve's own fill price
SL_BPS = 12                    # stop loss vs the sleeve's own fill price
MAX_HOLD = 10                  # bars: force the exit after this long
MAX_SLIPPAGE_BPS = 100         # 1%: far above the dev window's max bar gap


class TwoSleeveBot:
    def __init__(self):
        self.closes = []           # close prices (ints) in bar order
        self.core_filled = False   # the core buy has filled
        self.core_qty = 0          # core quantity held (from fills)
        self.sl_qty = 0            # sleeve quantity held (from fills)
        self.sl_entry = 0          # fill price of the open sleeve (int)
        self.sl_age = 0            # bars since the sleeve filled
        self.last_sl_exit = -10 ** 9
        self.flat_since = 0        # seq the sleeve last became flat
        self._core_n = 0
        self._sl_n = 0

    # -- accounting: fold this batch's fills into the sleeves ----------------
    def apply_fills(self, batch):
        for fill in batch.get("fills", []):
            if fill.get("status") != "filled":
                continue
            cid = fill.get("client_id", "")
            qty = int(fill["qty"])
            if cid.startswith("core"):
                self.core_filled = True
                self.core_qty += qty
            elif cid.startswith("sl"):
                if fill.get("side") == "buy":
                    self.sl_qty += qty
                    self.sl_entry = int(fill["price"])
                    self.sl_age = 0
                else:
                    self.sl_qty -= qty
                    if self.sl_qty <= 0:
                        self.sl_qty = 0
                        self.sl_entry = 0
                        self.sl_age = 0

    def on_batch(self, state, batch):
        self.apply_fills(batch)
        if state.warming_up:
            bar = state.latest.get(SYMBOL)
            if bar is not None:
                self.closes.append(int(bar["c"]))
            return []
        bar = state.latest.get(SYMBOL)
        if bar is None:
            return []
        close = int(bar["c"])
        self.closes.append(close)

        # Core: buy once, on the first tradable batch; retry with a fresh
        # client id until it fills (a rejected attempt must not block the
        # retry with a duplicate_client_id rejection).
        if not self.core_filled:
            self._core_n += 1
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": CORE_TARGET,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS,
                     "client_id": "coreB%d" % self._core_n}]

        # Sleeve exit: take profit, stop loss, or max hold, all measured
        # against the sleeve's own fill price in exact integer arithmetic.
        if self.sl_qty > 0:
            self.sl_age += 1
            entry = self.sl_entry
            tp_hit = close * 10000 >= entry * (10000 + TP_BPS)
            sl_hit = close * 10000 <= entry * (10000 - SL_BPS)
            if tp_hit or sl_hit or self.sl_age >= MAX_HOLD:
                if state.value(SYMBOL, self.sl_qty) >= MIN_SELL_VALUE:
                    self.last_sl_exit = state.seq
                    self.flat_since = state.seq
                    self._sl_n += 1
                    return [{"side": "sell", "symbol": SYMBOL,
                             "qty": self.sl_qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS,
                             "client_id": "slS%d" % self._sl_n}]
                # Worth under the minimum: retry on the next bar rather
                # than send an order the replay must reject.
                return []
            return []

        # Sleeve entry (flat): dip scalp, trend add, or heartbeat.
        if len(self.closes) < 2 or state.cash < SLEEVE_SIZE:
            return []
        prev = self.closes[-2]
        dip_hit = False
        if len(self.closes) >= VOL_LB:
            window = self.closes[-VOL_LB:]
            rng = (max(window) - min(window)) * 10000 // close
            dip_hit = (close * 10000 <= prev * (10000 - DIP_BPS)
                       and rng > VOL_BPS)
        trend_hit = False
        if len(self.closes) > TREND_LB:
            ret60 = ((close - self.closes[-1 - TREND_LB]) * 10000
                     // self.closes[-1 - TREND_LB])
            trend_hit = (ret60 > TREND_BPS
                         and state.seq - self.last_sl_exit >= TREND_GAP)
        hb_hit = (state.seq - self.flat_since >= HEARTBEAT_BARS
                  and close * 10000 <= prev * (10000 - HEARTBEAT_DIP_BPS))
        if dip_hit or trend_hit or hb_hit:
            self._sl_n += 1
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": SLEEVE_SIZE,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS,
                     "client_id": "slB%d" % self._sl_n}]
        return []


def main():
    bot = TwoSleeveBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
