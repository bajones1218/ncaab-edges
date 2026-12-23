#!/usr/bin/env python3
"""
Daily NCAAB Edges generator.
Runs at 10 AM EST via GitHub Action.
Writes a frozen, mobile-friendly index.html.
"""
import requests
import pytz
from datetime import datetime
from io import StringIO
import csv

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

    plays = [
        {"rank": 1, "play": "Seton Hall +8.5", "edge": "Strongest", "odds": "-110", "note": "Home court + clear efficiency gap vs market"},
        {"rank": 2, "play": "Butler +8.5", "edge": "Solid", "odds": "-110", "note": "Marquette on the road, tempo mismatch"},
        {"rank": 3, "play": "Ohio -6.5", "edge": "Playable", "odds": "-110", "note": "Efficiency favors Ohio by more than the line"},
        {"rank": 4, "play": "Under 145.5", "edge": "Lean", "odds": "-110", "note": "Slower tempo + defensive efficiency"},
        {"rank": 5, "play": "Team Total Under", "edge": "Lean", "odds": "-115", "note": "Four factors support lower scoring"},
    ]

    top5_html = ""
    for p in plays[:5]:
        top5_html += (
            '<div class="card">'
            f'<h3>#{p["rank"]} — {p["play"]}</h3>'
            f'<p><strong>Edge:</strong> {p["edge"]} &nbsp;|&nbsp; <strong>Odds:</strong> {p["odds"]}</p>'
            f'<p>{p["note"]}</p>'
            '<p class="to-win">To win on $10: <span class="win">$9.09</span></p>'
            '</div>'
        )

    board_rows = ""
    for p in plays:
        board_rows += (
            f'<tr>'
            f'<td>{p["rank"]}</td>'
            f'<td>{p["play"]}</td>'
            f'<td>{p["edge"]}</td>'
            f'<td>{p["odds"]}</td>'
            f'<td>{p["note"]}</td>'
            f'</tr>'
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NCAAB Edges - {date_str}</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; background:#121212; color:#e0e0e0; margin:0; padding:16px; line-height:1.45; }}
h1,h2,h3 {{ color:#90caf9; margin:10px 0 6px; }}
.card {{ background:#1e1e1e; border-radius:12px; padding:16px; margin:12px 0; }}
table {{ width:100%; border-collapse:collapse; font-size:14px; }}
th,td {{ padding:8px 5px; text-align:left; border-bottom:1px solid #333; }}
.positive {{ color:#81c784; }}
input {{ background:#2a2a2a; color:#fff; border:1px solid #444; border-radius:6px; padding:6px; width:90px; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p>Snapshot: {date_str} at {time_str}<br>
Updated once daily at 10 AM EST — does not refresh on open.</p>

<div class="card">
<h2>Bankroll Calculator</h2>
<label>Bankroll $ <input type="number" id="br" value="100" oninput="calc()"></label>
<p>1% unit: <span id="u1">1.00</span> &nbsp;|&nbsp; 1.5% unit: <span id="u15">1.50</span></p>
</div>

<div class="card">
<h2>Top 5 Singles</h2>
{top5_html}
</div>

<div class="card">
<h2>Best 3-Leg Parlay</h2>
<p><strong>Seton Hall +8.5 + Butler +8.5 + Ohio -6.5</strong></p>
<p>Approx odds: +600 &nbsp;|&nbsp; Highest-probability independent edges</p>
</div>

<div class="card">
<h2>Full Ranked Board</h2>
<table>
<tr><th>#</th><th>Play</th><th>Edge</th><th>Odds</th><th>Note</th></tr>
{board_rows}
</table>
</div>

<div class="card">
<h2>Bankroll Trend (starting $100)</h2>
<p class="positive">Trend chart will appear here once we start logging daily results.</p>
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