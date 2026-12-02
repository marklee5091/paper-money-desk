# Backtest: paper desk rules, 2021-01-01 to 2026-12-01

Start $500. Entry next day's open, fees 0.26%/side, slippage 0.1%. Same-day stop+target counts as a stop. No parameters tuned on this data.

| Version | End value | Total return | Per year | Worst drop | Trades | Win rate | Avg R | Profit factor | Time in market |
|---|---|---|---|---|---|---|---|---|---|
| A. Desk rules, today's 12 coins | $576 | +15% | +2.4% | -14% | 139 | 40% | +0.10R | 1.19 | 25% |
| B. No market filter, 12 coins | $575 | +15% | +2.4% | -15% | 141 | 41% | +0.12R | 1.16 | 26% |
| C. Desk rules, 22 coins incl. crashed/delisted | $726 | +45% | +6.5% | -15% | 222 | 44% | +0.19R | 1.32 | 34% |
| Buy and hold Bitcoin | $1,018 | +104% | | -77% | 1 | | | | 100% |

## Return by calendar year

| Year | A. | B. | C. |
|---|---|---|---|
| 2021 | +17.0% | +16.1% | +39.1% |
| 2022 | +0.5% | +1.2% | +1.0% |
| 2023 | +1.6% | +2.6% | +4.0% |
| 2024 | +8.4% | +7.0% | +12.5% |
| 2025 | -10.2% | -10.5% | -10.4% |
| 2026 | -0.8% | -0.4% | -1.3% |

## How trades ended and which setup worked
- A. Desk rules, today's 12 coins: exits {'target': 42, 'stop': 68, 'time': 29, 'data ended': 0}; breakout 139 trades avg +0.10R, pullback 0 trades avg +0.00R; fees $34
- B. No market filter, 12 coins: exits {'target': 42, 'stop': 67, 'time': 32, 'data ended': 0}; breakout 141 trades avg +0.12R, pullback 0 trades avg +0.00R; fees $40
- C. Desk rules, 22 coins incl. crashed/delisted: exits {'target': 73, 'stop': 105, 'time': 44, 'data ended': 0}; breakout 222 trades avg +0.19R, pullback 0 trades avg +0.00R; fees $66

## Monte Carlo (version A trades reshuffled 10,000 times, next 100 trades at 1% risk)
- Middle outcome +9.6%, bad case (5th pct) -11.5%, good case (95th pct) +36.5%
- Chance the next 100 trades lose money: 24%

## Market filter
- Days risk-on 551, neutral 884, risk-off 726, other 0