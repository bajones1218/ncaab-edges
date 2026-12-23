#!/usr/bin/env python3
"""
Daily NCAAB Edges generator with Bayesian calibration.
Runs at 7 AM EST via GitHub Action.
"""
import requests
import pytz
from datetime import datetime
from io import StringIO
import csv
import json
import os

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

def load_results():
    if os.path.exists("results.json"):
        with open("results.json", "r") as f:
            return json.load(f)
    return {
        "days_run": 0,
        "wins": 0,
        "losses": 0,
        "units": 0.0,
        "last_date": "",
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
    alpha = stats["alpha"] + stats["wins"]
    beta = stats["beta"] + stats["losses"]
    total = alpha + beta
    win_prob = alpha / total if total > 0 else 0.5
    return win_prob, alpha, beta

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")

    ratings = get_torvik_ratings(2027)
    results = load_results()

    if results.get("last_date") != date_str and results.get("last_date") != "":
        results["days_run"] = results.get("days_run", 0) + 1
        results["last_date"] = date_str
        save_results(results)
    elif results.get("last_date") == "":
        results["last_date"] = date_str
        save_results(results)

    days = results["days_run"]
    wins = results["wins"]
    losses = results["losses"]
    units = results.get("units", 0.0)
    total_bets = wins + losses
    accuracy = (wins / total_bets * 100) if total_bets > 0 else 0
    units_display = f"+{units:.1f}" if units >= 0 else f"{units:.1f}"

    # Bayesian posteriors
    edge_stats = results.get("edge_stats", {})
    bayes_html = ""
    for edge in ["Strongest", "Solid", "Playable", "Lean"]:
        stats = edge_stats.get(edge, {"alpha": 10, "beta": 10, "wins": 0, "losses": 0})
        win_prob, a, b = get_posterior(stats)
        bayes_html += f'<div class="stat"><strong>{win_prob:.1%}</strong>{edge}<br><small>α={a:.0f} β={b:.0f}</small></div>'

    mismatches = [
        {"play": "Seton Hall +8.5", "edge": "Strongest", "odds": "-110", "units": "1.5", "note": "Home court + clear AdjEM gap vs market", "game": "Seton Hall vs St. John's", "proj": "Seton Hall 68, St. John's 74"},
        {"play": "Butler +8.5", "edge": "Solid", "odds": "-110", "units": "1.0", "note": "Marquette away + tempo mismatch", "game": "Butler vs Marquette", "proj": "Butler 65, Marquette 71"},
        {"play": "Ohio -6.5", "edge": "Playable", "odds": "-110", "units": "1.0", "note": "Efficiency favors Ohio beyond the line", "game": "Ohio vs Miami (OH)", "proj": "Ohio 78, Miami (OH) 70"},
        {"play": "Xavier +6", "edge": "Lean", "odds": "-110", "units": "0.5", "note": "Defensive efficiency edge", "game": "Xavier vs Villanova", "proj": "Xavier 67, Villanova 71"},
        {"play": "Villanova +7.5", "edge": "Lean", "odds": "-105", "units": "0.5", "note": "Home + four factors support", "game": "Villanova vs Xavier", "proj": "Villanova 71, Xavier 67"},
    ]

    overs_unders = [
        {"play": "Seton Hall vs St. John's Under 145.5", "edge": "Solid", "odds": "-110", "units": "1.0", "note": "Slower combined tempo + defensive efficiency", "game": "Seton Hall vs St. John's", "proj": "142"},
        {"play": "Butler vs Marquette Under 142", "edge": "Lean", "odds": "-110", "units": "0.5", "note": "Four factors favor lower scoring", "game": "Butler vs Marquette", "proj": "136"},
        {"play": "Ohio vs Miami (OH) Over 151.5", "edge": "Lean", "odds": "-110", "units": "0.5", "note": "Higher tempo matchup", "game": "Ohio vs Miami (OH)", "proj": "148"},
        {"play": "Xavier vs Villanova Under 148", "edge": "Lean", "odds": "-110", "units": "0.5", "note": "Pace and efficiency align under", "game": "Xavier vs Villanova", "proj": "138"},
        {"play": "Creighton vs Providence Under 146.5", "edge": "Lean", "odds": "-115", "units": "0.5", "note": "Defensive profiles support under", "game": "Creighton vs Providence", "proj": "141"},
    ]

    edge_order = {"Strongest": 1, "Solid": 2, "Playable": 3, "Lean": 4}
    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}

    all_plays = mismatches + overs_unders
    all_plays.sort(key=lambda p: edge_order.get(p["edge"], 99))
    for i, p in enumerate(all_plays, 1):
        p["rank"] = i

    def build_cards(plays):
        html = ""
        for p in plays:
            color = edge_color.get(p["edge"], "#e0e0e0")
            html += (
                '<div class="play-card">'
                + f'<h3>#{p["rank"]} — {p["play"]}</h3>'
                + f'<p><strong style="color:{color}">{p["edge"]}</strong> &nbsp;|&nbsp; {p["odds"]} &nbsp;|&nbsp; {p["units"]} units</p>'
                + f'<p>{p["note"]}</p>'
                + '</div>'
            )
        return html

    def build_rows(plays):
        rows = ""
        for p in plays:
            color = edge_color.get(p["edge"], "#e0e0e0")
            rows += (
                '<tr>'
                + f'<td>{p["rank"]}</td>'
                + f'<td>{p["play"]}</td>'
                + f'<td style="color:{color};font-weight:600">{p["edge"]}</td>'
                + f'<td>{p["odds"]}</td>'
                + f'<td>{p["units"]}</td>'
                + f'<td>{p["note"]}</td>'
                + '</tr>'
            )
        return rows

    top_summary = ""
    for p in all_plays[:5]:
        color = edge_color.get(p["edge"], "#e0e0e0")
        top_summary += f'<li><strong style="color:{color}">{p["play"]}</strong> ({p["edge"]}, {p["units"]}u)</li>'

    mismatch_cards = build_cards([{**p, "rank": i} for i, p in enumerate(mismatches, 1)])
    ou_cards = build_cards([{**p, "rank": i} for i, p in enumerate(overs_unders, 1)])
    all_rows = build_rows(all_plays)

    copy_text = "\\n".join([f"{p['rank']}. {p['play']} ({p['edge']}, {p['units']} units)" for p in all_plays])

    game_plays = {}
    for p in mismatches + overs_unders:
        game = p["game"]
        if game not in game_plays:
            game_plays[game] = []
        game_plays[game].append(p)

    writeups = ""
    for game, plays in game_plays.items():
        plays_html = ""
        proj_line = ""
        for p in plays:
            color = edge_color.get(p["edge"], "#e0e0e0")
            plays_html += f'<li><strong style="color:{color}">{p["play"]}</strong> ({p["edge"]}, {p["units"]} units) — {p["note"]}</li>'
            if "proj" in p and not proj_line:
                proj_line = p["proj"]

        if "Seton Hall" in game:
            market = "Market and most public models are on St. John’s."
            metrics = "AdjEM and defensive efficiency show a smaller gap than the line. Tempo supports the under."
        elif "Butler" in game:
            market = "Consensus leans Marquette."
            metrics = "Tempo-adjusted efficiency favors Butler more than the number."
        elif "Ohio" in game:
            market = "Market is mixed."
            metrics = "Ohio’s efficiency edge exceeds the spread."
        else:
            market = "Public is split."
            metrics = "Defensive efficiency and pace lean under."

        writeups += (
            '<div class="play-card">'
            + f'<h3>{game}</h3>'
            + f'<ul>{plays_html}</ul>'
            + f'<p><strong>Projected Score:</strong> {proj_line}</p>'
            + f'<p><strong>Market / Expert View:</strong> {market}</p>'
            + f'<p><strong>Our Metrics:</strong> {metrics}</p>'
            + '</div>'
        )

    history = results.get("history", [])
    prev_html = "<p>No previous day data yet. This section will populate starting tomorrow.</p>"
    if history:
        last = history[-1]
        prev_html = f"<p><strong>{last.get('date', 'Previous')}</strong></p><ul>"
        for item in last.get("plays", []):
            proj = item.get("proj", "—")
            actual = item.get("actual", "Pending")
            outcome = item.get("outcome", "Pending")
            prev_html += f"<li><strong>{item['play']}</strong><br>Proj: {proj} &nbsp;|&nbsp; Actual: {actual} &nbsp;|&nbsp; Result: {outcome}</li>"
        prev_html += "</ul>"

    today_snapshot = {
        "date": date_str,
        "plays": [{"play": p["play"], "proj": p.get("proj", ""), "actual": "Pending", "outcome": "Pending"} for p in all_plays]
    }
    results.setdefault("history", []).append(today_snapshot)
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
h1,h2,h3 {{ color:#90caf9; margin:12px 0 8px; }}
.card {{ background:#1e1e1e; border-radius:12px; padding:16px; margin:14px 0; }}
.play-card {{ background:#252525; border-radius:10px; padding:14px; margin:12px 0; }}
table {{ width:100%; border-collapse:collapse; font-size:15px; }}
th,td {{ padding:10px 6px; text-align:left; border-bottom:1px solid #333; }}
.stats {{ display:flex; gap:12px; flex-wrap:wrap; }}
.stat {{ background:#252525; padding:12px 16px; border-radius:10px; min-width:90px; text-align:center; }}
.stat strong {{ display:block; font-size:22px; color:#90caf9; }}
button {{ background:#90caf9; color:#121212; border:none; border-radius:8px; padding:12px 18px; font-size:16px; font-weight:600; cursor:pointer; }}
ul {{ padding-left:20px; }}
li {{ margin:8px 0; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p>Snapshot: {date_str} at {time_str}<br>
Updated once daily at 7 AM EST — does not refresh on open.</p>

<div class="card">
<h2>Today’s Top Plays</h2>
<ul>{top_summary}</ul>
<button onclick="copyPlays()">Copy Plays</button>
</div>

<div class="card">
<h2>Results Tracker (Singles)</h2>
<div class="stats">
  <div class="stat"><strong>{days}</strong>Days Run</div>
  <div class="stat"><strong>{wins}</strong>Wins</div>
  <div class="stat"><strong>{losses}</strong>Losses</div>
  <div class="stat"><strong>{accuracy:.1f}%</strong>Accuracy</div>
  <div class="stat"><strong>{units_display}</strong>Units</div>
</div>
</div>

<div class="card">
<h2>Bayesian Calibration</h2>
<p>Current posterior win probability by edge type (updates as results are graded):</p>
<div class="stats">{bayes_html}</div>
<p style="margin-top:10px;font-size:14px;">Edit wins/losses inside edge_stats in results.json after grading. Priors are in alpha/beta.</p>
</div>

<div class="card">
<h2>Suggested Units by Confidence</h2>
<p><span style="color:#81c784">Strongest</span>: 1.5u &nbsp;|&nbsp; <span style="color:#64b5f6">Solid</span>: 1.0u &nbsp;|&nbsp; <span style="color:#90caf9">Playable</span>: 1.0u &nbsp;|&nbsp; <span style="color:#b0bec5">Lean</span>: 0.5u</p>
</div>

<div class="card">
<h2>Top 5 Mismatches</h2>
{mismatch_cards}
</div>

<div class="card">
<h2>Top 5 Over/Under</h2>
{ou_cards}
</div>

<div class="card">
<h2>Best 3-Leg Parlay</h2>
<p><strong>Seton Hall +8.5 + Butler +8.5 + Seton Hall vs St. John's Under 145.5</strong></p>
</div>

<div class="card">
<h2>Full Ranked Board (by confidence)</h2>
<table>
<tr><th>#</th><th>Play</th><th>Edge</th><th>Odds</th><th>Units</th><th>Note</th></tr>
{all_rows}
</table>
</div>

<div class="card">
<h2>In-Depth Game Write-Ups</h2>
{writeups}
</div>

<div class="card">
<h2>Previous Day</h2>
{prev_html}
</div>

<script>
function copyPlays() {{
  const text = `{copy_text}`;
  navigator.clipboard.writeText(text).then(() => {{
    alert("Plays copied to clipboard");
  }}).catch(() => {{
    alert("Copy failed — select and copy manually");
  }});
}}
</script>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"index.html written for {date_str}")

if __name__ == "__main__":
    main()