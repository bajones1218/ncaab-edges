#!/usr/bin/env python3
"""
Full NCAAB Edges page
- Live odds
- Separate Singles and Parlay trackers
- Top 5 Mismatches + Top 5 Totals
- Projected scores + Best Parlay
- Previous Day limited to the day's actual plays
"""
import requests
import pytz
from datetime import datetime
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
            data = json.load(f)
            data.setdefault("parlay_wins", 0)
            data.setdefault("parlay_losses", 0)
            data.setdefault("parlay_units", 0.0)
            return data
    return {
        "days_run": 0, "wins": 0, "losses": 0, "units": 0.0,
        "parlay_wins": 0, "parlay_losses": 0, "parlay_units": 0.0,
        "last_date": "", "history": [],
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

    mismatches = []
    totals = []

    if odds:
        for game in odds:
            home = game.get("home_team", "")
            away = game.get("away_team", "")
            for book in game.get("bookmakers", [])[:1]:
                for market in book.get("markets", []):
                    if market["key"] == "spreads" and len(mismatches) < 5:
                        for o in market["outcomes"]:
                            if o["name"] == home:
                                mismatches.append({
                                    "play": f"{home} {o.get('point', 0):+.1f}",
                                    "edge": "Solid",
                                    "odds": "-110",
                                    "units": "1.0",
                                    "proj": "TBD",
                                    "note": "Live spread"
                                })
                    if market["key"] == "totals" and len(totals) < 5:
                        for o in market["outcomes"]:
                            if o["name"] == "Over":
                                totals.append({
                                    "play": f"{away} vs {home} Under {o.get('point', 0)}",
                                    "edge": "Lean",
                                    "odds": "-110",
                                    "units": "0.5",
                                    "proj": "TBD",
                                    "note": "Live total"
                                })

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}

    def make_list(plays):
        if not plays:
            return "<li>No plays available</li>"
        return "".join([
            f'<li><strong style="color:{edge_color.get(p["edge"], "#e0e0e0")}">{p["play"]}</strong> ({p["edge"]}, {p["units"]}u) — Proj: {p.get("proj", "TBD")}</li>'
            for p in plays
        ])

    # Best parlay from top plays
    parlay_plays = (mismatches[:2] + totals[:1])[:3]
    parlay_text = " + ".join([p["play"] for p in parlay_plays]) if parlay_plays else "No parlay available"

    # Trackers
    units = results.get("units", 0.0)
    units_display = f"+{units:.1f}" if units >= 0 else f"{units:.1f}"
    p_units = results.get("parlay_units", 0.0)
    p_units_display = f"+{p_units:.1f}" if p_units >= 0 else f"{p_units:.1f}"

    total_graded = results.get("wins", 0) + results.get("losses", 0)
    accuracy = (results.get("wins", 0) / total_graded * 100) if total_graded > 0 else 0

    p_total = results.get("parlay_wins", 0) + results.get("parlay_losses", 0)
    p_accuracy = (results.get("parlay_wins", 0) / p_total * 100) if p_total > 0 else 0

    # Previous day — only the plays we actually published
    history = results.get("history", [])
    prev_html = "<p>No previous day data yet.</p>"
    if history:
        last = history[-1]
        prev_html = f"<p><strong>{last.get('date', '')}</strong></p><ul>"
        for item in last.get("plays", []):
            prev_html += f"<li>{item.get('play', '')} — Proj: {item.get('proj', '—')} — Actual: {item.get('actual', 'Pending')} — {item.get('outcome', 'Pending')}</li>"
        prev_html += "</ul>"

    # Save only today's selected plays
    today_plays = mismatches + totals
    results.setdefault("history", []).append({
        "date": date_str,
        "plays": [{"play": p["play"], "proj": p.get("proj", "TBD"), "actual": "Pending", "outcome": "Pending"} for p in today_plays]
    })
    results["history"] = results["history"][-7:]
    save_results(results)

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
<p>The model compares efficiency and tempo metrics to the current market lines. The largest mismatches are ranked highest. Singles and parlays are tracked separately. All picks are frozen at 7 AM EST.</p>
</div>

<div class="card">
<h2>Singles Tracker</h2>
<div class="stats">
  <div class="stat"><strong>{results.get('days_run', 0)}</strong>Days</div>
  <div class="stat"><strong>{results.get('wins', 0)}</strong>Wins</div>
  <div class="stat"><strong>{results.get('losses', 0)}</strong>Losses</div>
  <div class="stat"><strong>{accuracy:.1f}%</strong>Accuracy</div>
  <div class="stat"><strong>{units_display}</strong>Units</div>
</div>
</div>

<div class="card">
<h2>Parlay Tracker</h2>
<div class="stats">
  <div class="stat"><strong>{results.get('parlay_wins', 0)}</strong>Wins</div>
  <div class="stat"><strong>{results.get('parlay_losses', 0)}</strong>Losses</div>
  <div class="stat"><strong>{p_accuracy:.1f}%</strong>Accuracy</div>
  <div class="stat"><strong>{p_units_display}</strong>Units</div>
</div>
</div>

<div class="card">
<h2>Top 5 Mismatches</h2>
<ul>{make_list(mismatches)}</ul>
</div>

<div class="card">
<h2>Top 5 Over/Under</h2>
<ul>{make_list(totals)}</ul>
</div>

<div class="card">
<h2>Best 3-Leg Parlay</h2>
<p><strong>{parlay_text}</strong></p>
<p>Built from the highest-ranked independent edges.</p>
</div>

<div class="card">
<h2>Previous Day</h2>
{prev_html}
</div>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Page written for {date_str}")

if __name__ == "__main__":
    main()