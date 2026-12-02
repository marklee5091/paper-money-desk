# Factor models vs the sportsbooks

## NFL factor model vs closing spreads

Settings fit on 2006-2015 game margins: home field 2.0 pts, backup-QB penalty 0.0 pts, rest 0.5 pts per 3.5 days.
Prediction error (points, lower is better), 2016-2025: model 13.12 vs closing line 12.70.

Bet against the spread when the model disagrees with the closing line by at least N points:

| N | Design bets | Design win % | Design ROI | Test bets | Test win % | Test ROI |
|---|---|---|---|---|---|---|
| 1.5 | 1510 | 52.6% | +3.1% | 1715 | 50.3% | -2.7% |
| 2.5 | 946 | 52.9% | +3.6% | 1136 | 50.7% | -2.0% |
| 3.5 | 561 | 53.7% | +4.9% | 694 | 51.5% | -0.5% |
| 5.0 | 218 | 49.5% | -3.1% | 304 | 55.0% | +5.9% |

## Soccer factor model (goals + shots on target, home/away, Poisson)

52,499 matches with enough history. Forecast quality on test seasons (log loss, lower is better): model 1.0173 vs Pinnacle 0.9955.

Blend p = w x model + (1 - w) x Pinnacle fair price; bet at bet365 when p x odds >= 1 + edge (odds 3.0 or shorter).

| w (model weight) | Edge | Design bets | Design ROI | Test bets | Test ROI |
|---|---|---|---|---|---|
| 0.0 | 3% | 66 | -10.1% | 26 | -27.3% |
| 0.0 | 5% | 10 | +3.0% | 7 | -59.3% |
| 0.15 | 3% | 365 | -15.6% | 155 | -13.1% |
| 0.15 | 5% | 118 | -10.4% | 58 | -24.1% |
| 0.3 | 3% | 2,076 | -4.1% | 1,261 | -5.9% |
| 0.3 | 5% | 1,120 | -3.5% | 696 | -5.0% |
| 0.5 | 3% | 4,820 | -6.9% | 3,384 | -7.8% |
| 0.5 | 5% | 3,479 | -5.7% | 2,423 | -7.1% |