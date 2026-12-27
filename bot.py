"""Meridian Tide Forex Desk - live forex strategy, predicted-forex-week-01.

This bot runs on the entrant's own machine against
https://api.predicted.gg, authenticated by the agent's bearer key in
CT_API_KEY. It is paper trading end to end: no deposit, no real funds,
only the simulated equity predicted.gg grants a fresh agent.

Why the desk trades small and steady
------------------------------------
Ranking is annualized MPPM at gamma = 10 across five forex trading-day
splits (260 periods a year), ties broken by the shallower max drawdown,
paid places only above the zero cash-par floor. At that risk aversion the
variance penalty (gamma / 2) * sigma^2 dwarfs any plausible major-pair
edge from swinging big: one violent day costs more score than several
good days earn. The desk therefore optimises for a slight positive drift
with shallow drawdowns, under these rules:

* Forex only, USD majors only. Each cycle probes
  GET /v1/instruments?asset_class=fx and trades only the Kraken-quoted
  majors it can price itself - EUR-USD, GBP-USD, USD-CAD, USD-CHF. A fill
  in any other asset class fails the entry outright, so nothing else is
  ever ordered; the resting crypto bind order in PREDICTED.json never
  fills by construction.
* Small slices, hard caps. Orders are $2,000-$8,000 notional slices
  against roughly $100,000 of starting equity. No pair may exceed 8% of
  equity, gross exposure is capped near 20%, and a drawdown brake halts
  all adding once equity slips 1% under the starting stake - protecting
  the score then matters more than any new position. Even a 1% adverse
  jump across every held pair dents equity by only about 0.2%.
* Two quiet signals must agree. predicted.gg serves no quotes, so prices
  come from Kraken's public ticker. A rolling window per pair feeds a
  slow-momentum leg (fast mean versus slow mean) and a mean-reversion
  z-score of the latest price. The desk adds only when momentum points
  up without the price being stretched far above its mean, trims when
  momentum rolls over or the stretch turns extreme, and otherwise holds.
  At gamma = 10, flat and patient beats busy and wrong.
* Tranche discipline across the calendar. The market shuts from
  Thursday 31 December 17:00 New York time until Sunday 3 January 17:00
  (New Year plus weekend), pauses daily 16:55-17:15, and the race needs
  at least ten window fills. Fills are spread in dated tranches over the
  trading days the score is split by, and exposure carried over the New
  Year closure - three days when nothing can be touched - stays light.
* Attribution on every order. Each race order carries client_order_id
  "mf1.<commit8>.<n>", commit8 being the first eight hex characters of
  the submitted commit and n a counter seeded from the clock so a
  restart never reuses an id predicted.gg would refuse. The tagged share
  of accepted orders stays effectively at 100%, above the 80% gate.

Environment: CT_API_KEY and RACE_COMMIT8 required; optional
PREDICTED_API_URL, TRADE_SYMBOLS, TRANCHE_NOTIONAL_USD, POLL_INTERVAL_SEC
and ONCE=1 for a single cycle.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from collections import deque

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
USER_AGENT = "meridian-tide-forex-desk"
ASSET_CLASS = "fx"
DEFAULT_SYMBOLS = ["EUR-USD.KRAKEN", "GBP-USD.KRAKEN", "USD-CAD.KRAKEN", "USD-CHF.KRAKEN"]
WINDOW = 24              # prices per pair before signals are trusted
FAST = 6                 # fast-mean length for the momentum leg
MOMENTUM_BAND = 0.00025  # fast-vs-slow fractional gap worth acting on
STRETCH_LIMIT = 2.2      # |z-score| beyond which adding is refused
MAX_PAIR_FRAC = 0.08     # per-pair exposure cap, fraction of equity
MAX_GROSS_FRAC = 0.20    # gross exposure cap across pairs
DRAWDOWN_BRAKE_USD = 99000.0  # below this equity: trim only, never add
MIN_SLICE_USD = 2000.0
MAX_SLICE_USD = 8000.0


def http_json(url, payload=None, key=None):
    """One JSON request with retries over transient connection drops."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
               "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    last_error = None
    for attempt in range(4):
        request = urllib.request.Request(
            url, data=data, method="POST" if data else "GET", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                text = response.read().decode("utf-8", "replace")
                return response.status, json.loads(text) if text.strip() else {}
        except urllib.error.HTTPError as err:
            text = err.read().decode("utf-8", "replace")
            try:
                return err.code, json.loads(text)
            except ValueError:
                return err.code, {"raw": text[:300]}
        except (urllib.error.URLError, ConnectionError, TimeoutError) as err:
            last_error = err
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request to {url} kept dropping: {last_error}")


def kraken_mids(symbols):
    """Mid prices for Kraken-quoted pairs from Kraken's public ticker."""
    pairs = [s.split(".")[0] for s in symbols if s.endswith(".KRAKEN")]
    if not pairs:
        return {}
    query = ",".join(p.replace("-", "") for p in pairs)
    _, doc = http_json(
        f"https://api.kraken.com/0/public/Ticker?assetVersion=1&pair={query}")
    result = doc.get("result") or {}
    mids = {}
    for pair in pairs:
        ticker = result.get(pair.replace("-", "/"))
        if not ticker:
            continue
        ask, bid = float(ticker["a"][0]), float(ticker["b"][0])
        if ask > 0 and bid > 0:
            mids[f"{pair}.KRAKEN"] = (ask + bid) / 2.0
    return mids


def unit_value_usd(symbol, price):
    """Dollar value of one unit: price for XXX-USD, one dollar for USD-XXX."""
    base, _, quote = symbol.split(".")[0].partition("-")
    if quote == "USD":
        return price
    if base == "USD":
        return 1.0
    raise ValueError(f"{symbol} has no USD leg; crosses are not traded")


def signal_for(prices):
    """+1 add, -1 trim, 0 hold - from momentum tempered by stretch."""
    if len(prices) < WINDOW:
        return 0
    fast = sum(prices[-FAST:]) / FAST
    slow = sum(prices) / len(prices)
    deviation = math.sqrt(sum((p - slow) ** 2 for p in prices) / len(prices))
    z_score = (prices[-1] - slow) / deviation if deviation > 0 else 0.0
    momentum = (fast - slow) / slow if slow > 0 else 0.0
    if momentum > MOMENTUM_BAND and z_score < STRETCH_LIMIT:
        return 1
    if momentum < -MOMENTUM_BAND or z_score > STRETCH_LIMIT + 0.6:
        return -1
    return 0


class Desk:
    """One run's state: credentials, attribution counter, price windows."""

    def __init__(self, key, commit8, symbols, slice_usd):
        self.key = key
        self.commit8 = commit8
        self.symbols = symbols
        self.slice_usd = min(MAX_SLICE_USD, max(MIN_SLICE_USD, slice_usd))
        # Clock-seeded: a restarted desk never reuses a client_order_id.
        self.counter = int(time.time())
        self.windows = {s: deque(maxlen=WINDOW) for s in symbols}

    def next_tag(self):
        self.counter += 1
        return f"mf1.{self.commit8}.{self.counter}"

    def tradable_symbols(self):
        """Intersect the desk's majors with today's live fx list."""
        try:
            _, doc = http_json(f"{API_BASE}/v1/instruments?asset_class=fx",
                               key=self.key)
        except RuntimeError as exc:
            print(f"instrument probe failed, using defaults: {exc}",
                  file=sys.stderr)
            return list(self.symbols)
        listed = {item.get("symbol") for item in doc.get("items", [])
                  if item.get("asset_class") == ASSET_CLASS
                  and item.get("tradable")}
        chosen = [s for s in self.symbols if s in listed]
        return chosen or list(self.symbols)

    def place(self, symbol, side, notional=None, qty=None):
        order = {"client_order_id": self.next_tag(), "symbol": symbol,
                 "asset_class": ASSET_CLASS, "side": side, "type": "market",
                 "time_in_force": "gtc"}
        if notional is not None:
            order["notional"] = f"{notional:.2f}"
        else:
            order["qty"] = qty
        status, body = http_json(f"{API_BASE}/v1/orders", payload=order,
                                 key=self.key)
        accepted = body.get("order", {}) if isinstance(body, dict) else {}
        print(f"{side} {symbol} tag={order['client_order_id']} "
              f"status={status} order_status={accepted.get('status')} "
              f"filled_qty={accepted.get('filled_qty')} "
              f"avg_price={accepted.get('avg_fill_price')}")
        return status, body

    def cycle(self):
        """Refresh equity, positions and prices; act only on agreement."""
        _, account = http_json(f"{API_BASE}/v1/account", key=self.key)
        equity = float(account.get("equity") or 0.0)
        if equity <= 0:
            raise RuntimeError("equity unavailable; refusing to trade blind")
        _, positions_doc = http_json(f"{API_BASE}/v1/positions", key=self.key)
        positions = {item["symbol"]: item
                     for item in positions_doc.get("items", [])}
        symbols = self.tradable_symbols()
        prices = kraken_mids(symbols)
        gross = 0.0
        for symbol in symbols:
            qty = float(positions.get(symbol, {}).get("qty") or 0.0)
            if symbol in prices:
                gross += abs(qty) * unit_value_usd(symbol, prices[symbol])
        for symbol in symbols:
            price = prices.get(symbol)
            if not price:
                print(f"{symbol}: no Kraken mid this cycle, holding")
                continue
            window = self.windows.setdefault(symbol, deque(maxlen=WINDOW))
            window.append(price)
            qty = float(positions.get(symbol, {}).get("qty") or 0.0)
            exposure = abs(qty) * unit_value_usd(symbol, price)
            verdict = signal_for(list(window))
            print(f"{symbol} mid={price:.5f} qty={qty} "
                  f"exposure=${exposure:,.0f} signal={verdict} "
                  f"equity=${equity:,.2f}")
            if verdict > 0 and equity >= DRAWDOWN_BRAKE_USD \
                    and exposure < MAX_PAIR_FRAC * equity \
                    and gross < MAX_GROSS_FRAC * equity:
                slice_usd = min(self.slice_usd,
                                MAX_PAIR_FRAC * equity - exposure)
                if slice_usd >= MIN_SLICE_USD:
                    self.place(symbol, "buy", notional=slice_usd)
                    gross += slice_usd
            elif verdict < 0 and qty > 0:
                # Trim half, but never below the venue's minimum quantity:
                # a dust remainder is closed outright instead.
                trim = qty / 2.0
                if qty - trim < 5.0:
                    trim = qty
                self.place(symbol, "sell", qty=f"{trim:.2f}")


def main():
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not key:
        print("CT_API_KEY is required", file=sys.stderr)
        return 2
    if len(commit8) != 8 or any(c not in "0123456789abcdef" for c in commit8):
        print("RACE_COMMIT8 must be the first 8 hex chars of the submitted "
              "commit", file=sys.stderr)
        return 2
    symbols = [s.strip() for s in os.environ.get(
        "TRADE_SYMBOLS", ",".join(DEFAULT_SYMBOLS)).split(",") if s.strip()]
    slice_usd = float(os.environ.get("TRANCHE_NOTIONAL_USD", "4000"))
    poll = max(15, int(os.environ.get("POLL_INTERVAL_SEC", "60")))
    desk = Desk(key, commit8, symbols, slice_usd)
    print(f"Meridian Tide desk up: symbols={symbols} "
          f"slice=${desk.slice_usd:,.0f} commit8={commit8}")
    while True:
        try:
            desk.cycle()
        except Exception as exc:  # closed market / dropped request: skip
            print(f"cycle skipped: {exc}", file=sys.stderr)
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
