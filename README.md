# Meridian Tide Forex Desk

[![make.fun bounty](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/shincanx/meridian-tide-forex-d28b/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/shincanx/meridian-tide-forex-d28b/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

A live forex paper-trading bot for the make.fun bounty
[predicted-forex-week-01](https://make.fun/bounty/predicted-forex-week-01)
(Race a live forex bot on predicted.gg for a week), racing as
**Meridian Tide Forex Desk** (`meridian-tide-forex-desk-q9xx`) on
predicted.gg. Paper trading only: no deposit, no real funds.

## Why it trades small and steady

Ranking is annualized MPPM at gamma = 10 over five forex trading-day
splits (260 periods a year), ties broken by the shallower max drawdown,
paid places only above the zero cash-par floor. At that risk aversion the
variance penalty `(gamma / 2) * sigma^2` means one violent day costs more
score than several good days earn, so this desk aims for a slight
positive drift with shallow drawdowns rather than heroic swings.

- **Forex only, USD majors only.** EUR-USD, GBP-USD, USD-CAD and USD-CHF
  on the Kraken venue, intersected each cycle with the live
  `GET /v1/instruments?asset_class=fx` list. A fill in any other asset
  class fails the entry, so nothing else is ever ordered.
- **Small slices, hard caps.** Orders are $2,000-$8,000 notional slices
  against roughly $100,000 of starting equity. No pair may exceed 8% of
  equity, gross exposure is capped near 20%, and a drawdown brake halts
  adding once equity slips 1% under the starting stake. Even a 1%
  adverse jump across every held pair dents equity by only about 0.2%.
- **Two quiet signals must agree.** Prices come from Kraken's public
  ticker (predicted.gg serves no quotes). A rolling window per pair feeds
  a slow-momentum leg (fast mean vs slow mean) and a mean-reversion
  z-score. The desk adds only when momentum points up without the price
  being stretched far above its mean, trims when momentum rolls over or
  the stretch turns extreme, and otherwise holds. Flat is a position.
- **Tranche discipline.** The market shuts from Thursday 31 December
  17:00 New York time until Sunday 3 January 17:00 (New Year plus
  weekend), with a daily 16:55-17:15 pause, and the race needs at least
  ten window fills. Fills are spread in dated tranches across the trading
  days the score is split by, and exposure carried over the New Year
  closure - three days when nothing can be touched - stays light.
- **Attribution on every order.** Each race order carries
  `client_order_id` `mf1.<commit8>.<n>`, keeping the tagged share of
  accepted orders effectively at 100%, above the 80% gate.

## Layout

- `main.py` - sandbox entrypoint (Python 3.13, standard library only).
  Copies `PREDICTED.json` byte-identically into the directory named by
  `MAKEFUN_OUTPUT_DIR`. No network, no secrets.
- `PREDICTED.json` - bind receipt: agent handle, the far-below-touch
  resting bind order carrying the deterministic `mf1:` nonce, and the
  signed receipt from predicted.gg. The bind order never fills.
- `bot.py` - the live strategy above. Runs outside the sandbox with
  `CT_API_KEY` and `RACE_COMMIT8` in the environment; `ONCE=1` runs a
  single cycle.
- `LICENSE` - MIT.

## Running the bot

```sh
CT_API_KEY=... RACE_COMMIT8=<first 8 hex of the submitted commit> python3 bot.py
```

Optional: `TRADE_SYMBOLS`, `TRANCHE_NOTIONAL_USD` (slice size, clamped
to $2,000-$8,000), `POLL_INTERVAL_SEC`, `PREDICTED_API_URL`.
