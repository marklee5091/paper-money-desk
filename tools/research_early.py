"""Can a model built from past results beat the EARLY odds (before the line moves)?

Soccer (football-data.co.uk): pre-match odds are collected days before kickoff (Pinnacle PSH/PSD/PSA,
bet365 B365*); closing odds (PSC*) are the sharpest price. For each match the factor model from
research_models (goals + shots on target, home/away, Poisson) gives chances using only earlier games.

Strategy: blend p = w * model + (1 - w) * Pinnacle EARLY fair price, bet the early price at bet365 or
Pinnacle when p * odds >= 1 + edge. Score: profit, and closing-line value (CLV) = our odds x Pinnacle
closing fair chance - 1. Positive CLV on hundreds of bets = the model saw the line move coming.
Design seasons 2017/18-2021/22 pick (w, edge); test seasons 2022/23-2025/26 judge it. Split by league tier.
Run via: python tools/run.py tools/research_early.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import research_models as RM  # noqa: E402
import research_sports as RS  # noqa: E402

TOP = {"E0", "D1", "I1", "SP1", "F1"}


def tier(lg):
    return "Top 5 leagues" if lg in TOP else "Other leagues"


def main():
    rows = RS.soccer_rows()
    preds = list(RM.soccer_model_rows(rows))
    design = lambda r: r["_season"] in RS.DESIGN_SEASONS
    results = []
    L = ["# Model vs EARLY odds (soccer)", "",
         f"{len(preds):,} matches. Bets placed at the early price; CLV measured against Pinnacle's closing fair price.", "",
         "| Book | Model weight | Edge | Tier | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for book in ("PS", "B365"):
        for w in (0.0, 0.2, 0.35, 0.5):
            for e in (0.02, 0.04):
                agg = {}
                for r, m in preds:
                    early = [RS.f(r.get(k)) for k in ("PSH", "PSD", "PSA")]
                    close = [RS.f(r.get(k)) for k in ("PSCH", "PSCD", "PSCA")]
                    bk = [RS.f(r.get(f"{book}{k}")) for k in "HDA"]
                    if not (all(early) and all(close) and all(bk)):
                        continue
                    fe, fc = RS.no_vig(early), RS.no_vig(close)
                    for i, res in enumerate("HDA"):
                        p = w * m[i] + (1 - w) * fe[i]
                        if bk[i] > 6.0 or bk[i] * p < 1 + e:
                            continue
                        key = ("design" if design(r) else "test", tier(r["_league"]))
                        a = agg.setdefault(key, [0, 0.0, 0.0])
                        a[0] += 1
                        a[1] += (bk[i] - 1) if r["FTR"] == res else -1
                        a[2] += bk[i] * fc[i] - 1
                for t in ("Top 5 leagues", "Other leagues"):
                    d = agg.get(("design", t), [0, 0, 0]); te = agg.get(("test", t), [0, 0, 0])
                    f = lambda a, j: a[j] / a[0] * 100 if a[0] else 0
                    row = dict(book=book, w=w, edge=e, tier=t, design_n=d[0], design_roi=f(d, 1), design_clv=f(d, 2),
                               test_n=te[0], test_roi=f(te, 1), test_clv=f(te, 2))
                    results.append(row)
                    L.append(f"| {'Pinnacle' if book == 'PS' else 'bet365'} | {w} | {e * 100:.0f}% | {t} | {d[0]:,} | {f(d, 1):+.1f}% | {f(d, 2):+.1f}% | "
                             f"{te[0]:,} | {f(te, 1):+.1f}% | {f(te, 2):+.1f}% |")
    text = "\n".join(L)
    d = os.path.join(RS.ROOT, "reports", "sports")
    open(os.path.join(d, "early_odds_model.md"), "w", encoding="utf-8").write(text)
    json.dump(results, open(os.path.join(d, "early_odds_model.json"), "w"), indent=1)
    print(text)


if __name__ == "__main__":
    main()
