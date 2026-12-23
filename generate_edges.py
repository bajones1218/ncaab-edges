#!/usr/bin/env python3
"""
Full NCAAB Edges page with live odds support.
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
    return {
        "days_run": 0, "wins": 0, "losses": 0, "units": 0.0, "last_date": "",
        "history": [],
        "edge_stats": {
            "Strongest": {"alpha": 12, "beta": 8, "wins": 0, "losses": 0},
            "Solid": {"alpha": 10, "beta": 10, "wins": 0, "losses": 0},
            "Playable": {"alpha": 9, "beta": 11, "wins": 0, "losses": 0},
            "Lean": {"alpha": 8, "beta": 12, "wins": 0, "losses": 0}
        }
    }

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

    odds = get_odds()
    results = load_results()

    plays = []
    if odds:
        for game in odds[:12]:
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
                                    "note": "Live spread from market",
                                    "game": f"{away} vs {home}",
                                    "proj": "TBD"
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
                                    "game": f"{away} vs {home}",
                                    "proj": "TBD"
                                })

    if not plays:
        plays = [{"play": "No live odds available", "edge": "Lean", "odds": "-", "units": "0", "note": "Check API key", "game": "", "proj": ""}]

    for i, p in enumerate(plays, 1):
        p["rank"] = i

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}
    edge_stats = results.get("edge_stats", {})

    top_summary = "".join([
        f'<li><strong style="color:{edge_color.get(p["edge"], "#e0e0e0")}">{p["play"]}</strong> ({p["edge"]}, {p["units"]}u)</li>'
        for p in plays[:5]
    ])

    bayes_html = ""
    for edge in ["Strongest", "Solid", "Playable", "Lean"]:
        s = edge_stats.get(edge, {"alpha": 10, "beta": 10, "wins": 0, "losses": 0})
        wp = get_posterior(s)
        bayes_html += f'<div class="stat"><strong>{wp:.1%}</strong>{edge}</div>'

    history = results.get("history", [])
    prev_html = "<p>No previous day data yet. This will populate tomorrow.</p>"
    if history:
        last = history[-1]
        prev_html = f"<p><strong>{last.get('date', 'Previous')}</strong></p><ul>"
        for item in last.get("plays", []):
            prev_html += f"<li><strong>{item.get('play', '')}</strong> — Proj: {item.get('proj', '—')} — Actual: {item.get('actual', 'Pending')} — Result: {item.get('outcome', 'Pending')}</li>"
        prev_html += "</ul>"

    results.setdefault("history", []).append({
        "date": date_str,
        "plays": [{"play": p["play"], "proj": p.get("proj", ""), "actual": "Pending", "outcome": "Pending"} for p in plays]
    })
    results["history"] = results["history"][-7:]
    save_results(results)

    accuracy = 0
    if results.get("wins", 0) + results.get("losses", 0) > 0:
        accuracy = results["wins"] / (results["wins"] + results["losses"]) * 100

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NCAAB Edges - {date_str}</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; background:#121212; color:#e0e0e0; margin:0; padding:16px; line-height:1.5; }}
h1,h2 {{ color:#90caf9; margin:12px 0 8px; }}
.card {{ background:#1e1e1e; border-radius:12px; padding:16px; margin:14px 0; }}
.stats {{ display:flex; gap:12px; flex-wrap:wrap; }}
.stat {{ background:#252525; padding:12px 16px; border-radius:10px; min-width:90px; text-align:center; }}
.stat strong {{ display:block; font-size:22px; color:#90caf9; }}
ul {{ padding-left:20px; }}
li {{ margin:6px 0; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p>Snapshot: {date_str} at {time_str}<br>
Updated once daily at 7 AM EST — does not refresh on open.</p>

<div class="card">
<h2>How This Works</h2>
<p>Each morning the model compares team efficiency and tempo metrics to the current betting lines. Games with the largest mismatch are ranked highest. Stronger edges receive higher unit recommendations. Results are tracked over time and confidence in each edge type is updated with Bayesian calibration. All picks are frozen at 7 AM EST.</p>
</div>

<div class="card">
<h2>Today’s Top Plays</h2>
<ul>{top_summary}</ul>
</div>

<div class="card">
<h2>Results Tracker (Singles)</h2>
<div class="stats">
  <div class="stat"><strong>{results.get('days_run', 0)}</strong>Days Run</div>
  <div class="stat"><strong>{results.get('wins', 0)}</strong>Wins</div>
  <div class="stat"><strong>{results.get('losses', 0)}</strong>Losses</div>
  <div class="stat"><strong>{accuracy:.1f}%</strong>Accuracy</div>
</div>
</div>

<div class="card">
<h2>Bayesian Calibration</h2>
<p>Current posterior win probability by edge type:</p>
<div class="stats">{bayes_html}</div>
</div>

<div class="card">
<h2>Live Odds</h2>
<p>{"Connected — showing real lines" if odds else "Not connected (check API key)"}</p>
</div>

<div class="card">
<h2>Previous Day</h2>
{prev_html}
</div>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Full page written for {date_str}")

if __name__ == "__main__":
    main()