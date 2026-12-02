# Crypto strategy research: designed on 2021-2023, tested on 2024-today

Each strategy's setting was picked on 2021-2023 only (best Sharpe ratio), then run unchanged on 2024-today. 22 coins incl. crashed/delisted ones. Weekly rebalance (decide Sunday close, trade Monday open). Costs 0.36% per side.

| Strategy | Setting picked | Design 2021-23 return | Design max drop | Test 2024-today return | Test per year | Test max drop | Test Sharpe |
|---|---|---|---|---|---|---|---|
| BTC trend (hold BTC above its N-day avg) | N=50 | +162% | -40% | +9% | +3.0% | -40% | 0.25 |
| Coin basket trend (each coin above its N-day avg) | N=50 | +627% | -51% | -3% | -1.1% | -56% | 0.14 |
| Basket trend + BTC above 200-day | N=20 | +489% | -36% | -1% | -0.4% | -47% | 0.16 |
| Rotation (top K by momentum, above 100-day) | K=3,90d | +1793% | -82% | -64% | -29.4% | -84% | -0.20 |
| Buy and hold BTC | - | +28% | -77% | +35% | +11.0% | -53% | 0.46 |
| Buy and hold ETH | - | +132% | -79% | -25% | -9.6% | -68% | 0.18 |

## Design-period Sharpe for every setting tried (shows how sensitive each family is)
- BTC trend (hold BTC above its N-day avg): {'N=50': 0.94, 'N=150': 0.82, 'N=200': 0.51, 'N=100': 0.42}
- Coin basket trend (each coin above its N-day avg): {'N=50': 1.43, 'N=20': 1.31, 'N=200': 1.26, 'N=100': 1.18}
- Basket trend + BTC above 200-day: {'N=20': 1.58, 'N=50': 1.52, 'N=100': 1.42}
- Rotation (top K by momentum, above 100-day): {'K=3,90d': 1.46, 'K=5,90d': 1.37, 'K=5,30d': 1.26, 'K=3,30d': 1.05, 'K=1,90d': 0.91, 'K=1,30d': 0.84}