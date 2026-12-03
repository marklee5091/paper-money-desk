# Pro betting methods, tested on real odds

53,120 soccer matches (17 European leagues). Design 2017/18-2021/22, test 2022/23-2025/26 (unseen).
Flat 1-unit stakes. ROI = profit per bet. CLV = how much better the price was than Pinnacle's closing fair price.
A method only counts if it beats the current desk on the **test** seasons, on both ROI and CLV.

## 1. Removing the margin (bet365, edge 4%, odds up to 6)

| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |
|---|---|---|---|---|---|---|
| multiplicative | 873 | 1.72% | 1.81% | 254 | 3.86% | 0.62% |
| power | 542 | -2.98% | 2.26% | 138 | 9.45% | 2.59% |
| shin | 612 | 0.32% | 2.1% | 170 | 6.36% | 1.23% |

## 1b. Same, best price across books (line shopping)

| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |
|---|---|---|---|---|---|---|
| multiplicative | 2112 | -1.99% | 2.79% | 1381 | 0.88% | 2.98% |
| power | 1627 | -0.42% | 3.6% | 964 | 1.74% | 4.14% |
| shin | 1704 | 0.23% | 3.43% | 1016 | 2.58% | 3.86% |

## 2. Blend Pinnacle with the market average (power method)

| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |
|---|---|---|---|---|---|---|
| 0% market average | 542 | -2.98% | 2.26% | 138 | 9.45% | 2.59% |
| 25% market average | 450 | -0.37% | 2.48% | 72 | 6.96% | 3.1% |
| 50% market average | 406 | -5.72% | 2.73% | 35 | -31.0% | 4.51% |

## 3. Skip high-margin Pinnacle markets (power)

| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |
|---|---|---|---|---|---|---|
| no filter | 542 | -2.98% | 2.26% | 138 | 9.45% | 2.59% |
| margin under 4% | 383 | -6.04% | 2.45% | 67 | 16.06% | 3.93% |
| margin under 3% | 145 | 0.39% | 1.93% | 13 | 107.38% | 2.55% |

## 4. Edge threshold (power)

| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |
|---|---|---|---|---|---|---|
| 2%+ | 1614 | -0.12% | 1.42% | 456 | -1.73% | 1.08% |
| 3%+ | 944 | 2.46% | 1.84% | 245 | 4.18% | 1.78% |
| 4%+ | 542 | -2.98% | 2.26% | 138 | 9.45% | 2.59% |
| 5%+ | 310 | 11.02% | 2.59% | 77 | 10.53% | 2.97% |
| 6%+ | 176 | 16.8% | 3.86% | 39 | -31.15% | 1.66% |

## 4b. Odds range (power, edge 4%)

| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |
|---|---|---|---|---|---|---|
| 1.0-2.5 | 15 | -30.53% | -1.55% | 4 | 8.75% | 4.87% |
| 2.5-4.0 | 330 | 2.65% | 2.37% | 95 | -8.11% | 2.02% |
| 4.0-6.0 | 236 | -13.28% | 2.31% | 44 | 53.16% | 3.76% |
| 6.0-10 | 145 | 2.41% | 4.35% | 41 | -37.8% | -1.91% |
| 1.0-6.0 | 542 | -2.98% | 2.26% | 138 | 9.45% | 2.59% |

## 5. Staking (test seasons, bankroll multiple and worst drop)

| Rule | Staking | End bankroll (x start) | Worst drop |
|---|---|---|---|
| current desk (multiplicative) | flat 1% | 1.056 | 17.9% |
| current desk (multiplicative) | 30% Kelly, max 3% | 0.984 | 13.4% |
| current desk (multiplicative) | 50% Kelly, max 3% | 0.958 | 20.7% |
| current desk (multiplicative) | 100% Kelly, max 5% | 0.85 | 38.3% |
| power method | flat 1% | 1.115 | 14.1% |
| power method | 30% Kelly, max 3% | 0.992 | 13.3% |
| power method | 50% Kelly, max 3% | 0.971 | 19.6% |
| power method | 100% Kelly, max 5% | 0.898 | 35.1% |