# Mark V - from "does it feel good" to "does it measure good"

Same bot family as Mark IV, but now I could test it on history in minutes instead of waiting weeks.

## What I was trying to do in this version
- **Offline backtester** (`backtest/calistir.py`) that runs the *exact same classes* as the live bot on cached 1-minute candles, so backtest and live behavior can't drift apart.
- Replace the win-rate goal with **R-multiples** (profit divided by the amount risked at entry) and an expectancy target.
- **Dynamic leverage** (3x-8x) based on current volatility (ATR).
- Wider **minimum stop distance** (0.4% -> 0.8%) and a looser trailing stop after TP1, because trades were being closed by pure noise (average holding time was 6 minutes).
- **Exploration rate (15%)**: the Inspector had locked onto MACD for ~99% of 9,265 candidate signals and never gathered data on the other indicators.
- Separate file paths for backtest vs live, so a test can never overwrite live state.

## Result (90-day backtest, 10 pairs, 1-minute candles)
| | |
|---|---|
| Start -> end balance | $1,000 -> $336 (-66%) |
| Trades | 1,544 (359 TP, 566 SL, 619 break-even) |
| Win rate (TP) | 23.3% |
| Average R | -0.12 |
| Profit factor | 0.33 |
| Fees paid | $303 |

## What I got wrong (and learned)
- The signals had roughly **zero edge before costs**. Every trade paid about 0.18% round trip against a ~0.8% stop, which is about **0.22R per trade**. On a 1-minute chart that maths can't be fixed with better indicators.
- Take-profit 2 was capped to ~95% of the stop distance in 1,534 of 1,544 trades, so winners were small (~0.7R) while losers were -1.2R.
- Letting the bot tune itself on few trades produced overfitting, not skill.
These findings led to Mark VI: higher timeframes and fixed parameters.

## Run
```bash
python backtest/veri_indirici.py   # download data into backtest/veri_cache/
python backtest/calistir.py        # offline backtest
python core/engine.py              # live paper bot
```
`config/secure_keys.py` exists but is intentionally empty; it is git-ignored.virtual balance, real data).