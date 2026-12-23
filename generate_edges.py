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

    # Placeholder ranked plays (replace with live logic later)
    plays = [
        {"rank": 1, "play": "Seton Hall +8.5", "edge": "Strongest", "odds": "-110", "note": "Home court + clear efficiency gap vs market"},
        {"rank": 2, "play": "Butler +8.5", "edge": "Solid", "odds": "-110", "note": "Marquette on the road, tempo mismatch"},
        {"rank": 3, "play": "Ohio -6.5", "edge": "Playable", "odds": "-110", "note": "Efficiency favors Ohio by more than the line"},
        {"rank": 4, "play": "Under 145.5", "edge": "Lean", "odds": "-110", "note": "Slower tempo + defensive efficiency"},
        {"rank": 5, "play": "Team Total Under", "edge": "Lean", "odds": "-115", "note": "Four factors support lower scoring"},
    ]

    top5_html = ""
    for p in plays[:5]:
        top5_html += f"""
        <div class="card">
          <h3>#{p['rank']} — {p['play']}</h3>
          <p><strong>Edge:</strong> {p['edge']} &nbsp;|&nbsp; <strong>Odds:</strong> {p['odds']}</p>
          <p>{p['note']}</p>
          <p class="to-win">To win on $10: <span class="win">$9.09</span></p>
        </div>"""

    board_rows = ""
    for p in plays:
        board_rows += f"<tr><td>{p['rank']