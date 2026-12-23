#!/usr/bin/env python3
"""
Daily NCAAB Edges generator.
Runs at 10 AM EST via GitHub Action.
Pulls free public data and writes a frozen index.html.
"""
import requests
import pytz
from datetime import datetime
from io import StringIO
import csv

def get_torvik_ratings(year=2027):
    """Pull current Torvik team ratings CSV (public)."""
    url = f"https://barttorvik.com/{year}_team_results.csv"
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        reader = csv.DictReader(StringIO(r.text))
        ratings = {}
        for row in reader:
            team = row.get("team", "").strip()
            if team:
                ratings[team] = {
                    "adj_em": float(row.get("adjem", 0) or 0),
                    "adj_o": float(row.get("adjo", 0) or 0),
                    "adj_d": float(row.get("adjd", 0) or 0),
                    "tempo": float(row.get("adjt", 0) or 0),
                }
        return ratings
    except Exception as e:
        print(f"Torvik fetch failed: {e}")
        return {}

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")

    ratings = get_torvik_ratings(2027)

    # Placeholder games — replace with live odds pull once you add an API key
    # For now this writes a clean frozen page with the structure ready
    games = [
        {"matchup": "Seton Hall +8.5", "edge": "Strongest", "note": "Home court + efficiency gap"},
        {"matchup": "Butler +8.5", "edge": "Solid", "note": "Marquette away"},
        {"matchup": "Ohio -6.5", "edge": "Playable", "note": "Efficiency favors Ohio"},
    ]

    rows = ""
    for i, g in enumerate(games, 1):
        rows += f"<tr><td>{i}</td><td>{g['matchup']}</td><td>{g['edge']}</td><td>{g['note']}</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NCAAB Edges - {date_str}</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; background:#121212; color:#e0e0e0; margin:0; padding:16px; line-height:1.45; }}
h1,h2 {{ color:#90caf9; margin:8px 0; }}
.card {{ background:#1e1e1e; border-radius:12px; padding:16px; margin:12px 0; }}
table {{ width:100%; border-collapse:collapse; font-size:15px; }}
th,td {{ padding:8px 6px; text-align:left; border-bottom:1px solid #333; }}
.positive {{ color:#81c784; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p>Snapshot: {date_str} at {time_str}<br>
Updated once daily at 10 AM EST — does not refresh on open.</p>

<div class="card">
<h2>Today's Ranked Board</h2>
<table>
<tr><th>#</th><th>Play</th><th>Edge</th><th>Note</th></tr>
{rows}
</table>
</div>

<div class="card">
<h2>Bankroll Calculator</h2>
<label>Bankroll $ <input type="number" id="br" value="100" oninput="calc()" style="width:100px;padding:6px;background:#2a2a2a;color:#fff;border:1px solid #444;border-radius:6px;"></label>
<p>1% unit: <span id="u1">1.00</span> | 1.5% unit: <span id="u15">1.50</span></p>
</div>

<div class="card">
<p class="positive">This page is a frozen daily snapshot for consistent result tracking.</p>
<p>Next automatic update: tomorrow at 10 AM EST.</p>
</div>

<script>
function calc() {{
  const br = parseFloat(document.getElementById('br').value) || 0;
  document.getElementById('u1').textContent = (br * 0.01).toFixed(2);
  document.getElementById('u15').textContent = (br * 0.015).toFixed(2);
}}
calc();
</script>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"index.html written for {date_str}")

if __name__ == "__main__":
    main()
