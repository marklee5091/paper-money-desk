# Sharpline (paper money desk)

Fake-money crypto trading and sports betting, run once a day, with a phone app to follow it.
Nothing here connects to an exchange or sportsbook account, and nothing can spend real money.

**App:** the `docs/` folder is published with GitHub Pages. Open it on your phone and use
"Add to Home Screen".

## Daily run
GitHub Actions (`.github/workflows/daily.yml`) runs every morning at 14:00 UTC
(9:00 AM Toronto in winter). It can also be started by hand from the Actions tab ("Run workflow").

1. **Crypto market regime**: the `crypto-regime-analyzer` skill scores the whole market 0-100
   (CoinGecko + Binance public data).
2. **Crypto paper desk** (`tools/paper.py`, $500): buys breakouts (new 20-day high on 1.3x volume,
   in an uptrend) only when the market isn't risk-off. 1% risk per trade (0.5% when neutral),
   stop at 2x ATR, target at 2x risk, 14-day limit, max 6% total open risk, loss-limit pauses.
   Prices from Kraken's public API. Fees 0.26% and slippage 0.10% per side.
3. **Sports paper desk** (`tools/sports.py`, $500):
   - NFL Unders when 15+ mph wind is forecast at an open-air stadium within 48h (ESPN + Open-Meteo).
   - Value bets on NHL, NBA, NFL, MLB and 5 soccer leagues: the best price at 9 Ontario books
     beating Pinnacle's no-margin price by 4%+, odds 3.0 or shorter. Needs the `ODDS_API_KEY`
     repository secret (the-odds-api.com). Results settle from ESPN scores.
4. **App data**: `tools/export_dashboard.py` writes `docs/desk.json`. Results are committed back.

## Research (why these rules)
Every strategy was tuned on early years and scored on later years it had never seen.
- `reports/backtest/`: desk backtest 2021-today; strategy families; 38 coins and 4-hour bars.
- `reports/sports/sports_research.md`: NFL angles (5,474 games), soccer value betting
  (17 + 15 leagues), tennis (36,607 matches).
The research scripts (`tools/backtest.py`, `tools/research_*.py`) download their data into `data/`,
which is not committed.

## Run locally (optional)
```
pip install -r requirements.txt
python tools/run.py tools/paper.py status
python tools/run.py tools/sports.py status
```
`tools/run.py` makes Python trust the Windows certificate store (fixes SSL errors from antivirus HTTPS scanning).
Put `ODDS_API_KEY=...` in a local `.env` file (never committed) to run value bets locally.
If both a PC and GitHub run the desk, their records drift apart: use one.

## Credits
`.claude/skills/crypto-regime-analyzer` is from
[tradermonty/claude-trading-skills](https://github.com/tradermonty/claude-trading-skills) (MIT License, included).
Data: Kraken, Binance public market data, CoinGecko, ESPN, Open-Meteo, nflverse, football-data.co.uk,
tennis-data.co.uk, The Odds API.

Not financial advice. If gambling stops being fun, ConnexOntario is free and confidential: 1-866-531-2600.
