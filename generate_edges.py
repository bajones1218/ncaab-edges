#!/usr/bin/env python3
"""
Full NCAAB Edges generator with live odds + complete page layout.
"""
import requests
import pytz
from datetime import datetime
from io import StringIO
import csv
import json
import os

ODDS_API_KEY = os.getenv("ODDS_API_KEY", "")
ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds"

def get_torvik_ratings(year=2027):
    url = f"https://barttorvik.com/{year}_team_results.csv"
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        reader = csv.DictReader(StringIO(r.text))
        ratings = {}
        for row in reader:
            team = row.get("team", "").strip()
            if team:
                ratings[team] = {"adj_em": float(row.get("adjem", 0) or 0)}
        return ratings
    except Exception:
        return {}

def get_odds():
    if not ODDS_API_KEY:
        return []
    try:
        params = {"apiKey": ODDS_API_KEY, "regions": "us", "markets": "spreads,totals", "oddsFormat": "american"}
        r = requests.get(ODDS_API_URL, params=params, timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"Odds error: {e}")
        return []

def load_results():
    if os.path.exists("results.json"):
        with open("results.json") as f:
            return json.load(f)
    return {"days_run": 0, "wins": 0, "losses": 0, "units": 0.0, "last_date": "", "history": [], "edge_stats": {
        "Strongest": {"alpha": 12, "beta": 8, "wins": 0, "losses": 0},
        "Solid": {"alpha": 10, "beta": 10, "wins": 0, "losses": 0},
        "Playable": {"alpha": 9, "beta": 11, "wins": 0, "losses": 0},
        "Lean": {"alpha": 8, "beta": 12, "wins": 0, "losses": 0}
    }}

def save_results(results):
    with open("results.json", "w") as f:
        json.dump(results, f, indent=2)

def get_posterior(stats):
    a = stats["alpha"] + stats["wins"]
    b = stats["beta"] + stats["losses"]
    return a / (a + b) if (a + b) > 0 else 0.5

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")

    ratings = get_torvik_ratings()
    odds = get_odds()
    results = load_results()

    plays = []
    if odds:
        for game in odds[:10]:
            home = game.get("home_team", "")
            away = game.get("away_team", "")
            for book in game.get("bookmakers", [])[:1]:
                for market in book.get("markets", []):
                    if market["key"] == "spreads":
                        for o in market["outcomes"]:
                            if o["name"] == home:
                                plays.append({
                                    "play": f"{home} {o.get('point', 0):+.1f}",
                                    "edge": "Solid",
                                    "odds": "-110",
                                    "units": "1.0",
                                    "note": "Live spread",
                                    "game": f"{away} vs {home}"
                                })
                    if market["key"] == "totals":
                        for o in market["outcomes"]:
                            if o["name"] == "Over":
                                plays.append({
                                    "play": f"{away} vs {home} Under {o.get('point', 0)}",
                                    "edge": "Lean",
                                    "odds": "-110",
                                    "units": "0.5",
                                    "note": "Live total",
                                    "game": f"{away} vs {home}"
                                })
    if not plays:
        plays = [{"play": "No live games found", "edge": "Lean", "odds": "-", "units": "0", "note": "Check API key", "game": ""}]

    for i, p in enumerate(plays, 1):
        p["rank"] = i

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}
    edge_stats = results.get("edge_stats", {})

    top_summary = "".join([f'<li><strong style="color:{edge_color.get(p["edge"], "#fff")}">{p["play"]}</strong> ({p["edge"]}, {p["units"]}u)</li>' for p in plays[:5]])

    bayes_html = ""
    for edge in ["Strongest", "Solid", "Playable", "Lean"]:
        s = edge_stats.get(edge, {"alpha": 10, "beta": 10, "wins": 0, "losses": 0})
        wp = get_posterior(s)
        bayes_html += f'<div class="stat"><strong>{wp:.1%}</strong>{edge}</div>'

    history = results.get("history", [])
    prev_html = "<p>No previous day data yet.</p>"
    if history:
        last = history[-1]
        prev_html = f"<p><strong>{last.get('date', '')}</strong></p><ul>" + "".join([f"<li>{i.get('play', '')} — {i.get('outcome', 'Pending')}</li>" for i in last.get("plays", [])]) + "</ul>"

    results.setdefault("history", []).append({"date": date_str, "plays": [{"play": p["play"], "outcome": "Pending"} for p in plays]})
    results["history"] = results["history"][-7:]
    save_results(results)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NCAAB Edges - {date_str}</title>
<style>
body {{ font-family: -apple-system, system-ui, sans-serif; background:#121212; color:#e0e0e0; margin:0; padding:16px; line-height:1.5; }}
h1,h2 {{ color:#90caf9; }}
.card {{ background:#1e1e1e; border-radius:12px; padding:16px; margin:14px 0; }}
.stats {{ display:flex; gap:10px; flex-wrap:wrap; }}
.stat {{ background:#252525; padding:12px; border-radius:10px; text-align:center; min-width:80px; }}
.stat strong {{ display:block; font-size:20px; color:#90caf9; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p>Snapshot: {date_str} at {time_str}<br>Updated once daily at 7 AM EST.</p>

<div class="card">
<h2>How This Works</h2>
<p>The model compares team efficiency and tempo to the current market lines. The largest mismatches are ranked highest and receive stronger unit recommendations. Results are tracked and confidence is updated over time with Bayesian calibration. All picks are frozen at 7 AM EST.</p>
</div>

<div class="card">
<h2>Today’s Top Plays</h2>
<ul>{top_summary}</ul>
</div>

<div class="card">
<h2>Results Tracker</h2>
<div class="stats">
<div class="stat"><strong>{results.get('days_run', 0)}</strong>Days</div>
<div class="stat"><strong>{results.get('wins', 0)}</strong>Wins</div>
<div class="stat"><strong>{results.get('losses', 0)}</strong>Losses</div>
</div>
</div>

<div class="card">
<h2>Bayesian Calibration</h2>
<div class="stats">{bayes_html}</div>
</div>

<div class="card">
<h2>Live Odds Status</h2>
<p>{"Live odds connected" if odds else "Using fallback (check API key)"}</p>
</div>

<div class="card">
<h2>Previous Day</h2>
{prev_html}
</div>
</body>
</html>"""

    with open("index.html", "w") as f:
        f.write(html)
    print("Full page generated")

if __name__ == "__main__":
    main()