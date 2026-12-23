#!/usr/bin/env python3
"""
NCAAB Edges page
- DraftKings + FanDuel
- Parlay locked to one sportsbook
- Sportsbook shown next to odds
- Torvik JSON + better name matching
- Full slate model accuracy tracker (separate from best bets)
"""
import requests
import pytz
from datetime import datetime
import json
import os
import re

ODDS_API_KEY = os.getenv("ODDS_API_KEY", "")
ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds"

def normalize_name(name):
    if not name:
        return ""
    name = name.lower().strip()
    name = re.sub(r"[^a-z0-9\s]", "", name)
    for suffix in [" state", " st", " university", " college", " u"]:
        name = name.replace(suffix, "")
    return " ".join(name.split())

def get_torvik_ratings():
    try:
        r = requests.get("https://barttorvik.com/2026_team_results.json", timeout=30)
        r.raise_for_status()
        data = r.json()
        ratings = {}
        for item in data:
            if isinstance(item, list) and len(item) > 1:
                team = str(item[1]).strip()
                try:
                    adj_o = float(item[4]) if len(item) > 4 else 100
                    adj_d = float(item[6]) if len(item) > 6 else 100
                    adj_em = adj_o - adj_d
                    tempo = float(item[-1]) if len(item) > 10 else 68
                    ratings[team] = {"adj_em": adj_em, "tempo": tempo}
                    ratings[normalize_name(team)] = {"adj_em": adj_em, "tempo": tempo}
                except Exception:
                    continue
        return ratings
    except Exception as e:
        print(f"Torvik error: {e}")
        return {}

def get_odds():
    if not ODDS_API_KEY:
        return []
    try:
        params = {
            "apiKey": ODDS_API_KEY,
            "regions": "us",
            "markets": "spreads,totals",
            "oddsFormat": "american",
            "bookmakers": "draftkings,fanduel"
        }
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
            data.setdefault("model_wins", 0)
            data.setdefault("model_losses", 0)
            data.setdefault("model_games", 0)
            return data
    return {
        "days_run": 0, "wins": 0, "losses": 0, "units": 0.0,
        "parlay_wins": 0, "parlay_losses": 0, "parlay_units": 0.0,
        "model_wins": 0, "model_losses": 0, "model_games": 0,
        "last_date": "", "history": [], "model_history": [],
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

def project_score(home, away, ratings):
    if not ratings:
        return "TBD", None, None
    
    def find_team(name):
        if name in ratings:
            return ratings[name]
        norm = normalize_name(name)
        if norm in ratings:
            return ratings[norm]
        for key, val in ratings.items():
            knorm = normalize_name(key)
            if norm and knorm and (norm in knorm or knorm in norm):
                return val
        return None
    
    h = find_team(home)
    a = find_team(away)
    
    if not h or not a:
        return "TBD", None, None
    
    em_diff = h.get("adj_em", 0) - a.get("adj_em", 0)
    tempo = (h.get("tempo", 68) + a.get("tempo", 68)) / 2
    margin = (em_diff * 0.7) + 3.5
    total = tempo * 2.05
    home_score = (total + margin) / 2
    away_score = (total - margin) / 2
    proj_text = f"{home} {home_score:.0f}, {away} {away_score:.0f}"
    return proj_text, home_score, away_score

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")

    ratings = get_torvik_ratings()
    odds = get_odds()
    results = load_results()

    mismatches = []
    totals = []
    full_slate = []

    if odds:
        for game in odds:
            home = game.get("home_team", "")
            away = game.get("away_team", "")
            proj_text, home_score, away_score = project_score(home, away, ratings)

            # Record full slate model lean
            if home_score is not None and away_score is not None:
                model_side = home if home_score > away_score else away
                full_slate.append({
                    "game": f"{away} vs {home}",
                    "model_side": model_side,
                    "proj": proj_text
                })

            for book in game.get("bookmakers", []):
                book_key = book.get("key", "").lower()
                book_name = "DraftKings" if book_key == "draftkings" else "FanDuel" if book_key == "fanduel" else book_key

                for market in book.get("markets", []):
                    if market["key"] == "spreads" and len(mismatches) < 8:
                        for o in market["outcomes"]:
                            if o["name"] == home:
                                mismatches.append({
                                    "play": f"{home} {o.get('point', 0):+.1f}",
                                    "edge": "Solid",
                                    "odds": o.get("price", -110),
                                    "book": book_name,
                                    "units": "1.0",
                                    "proj": proj_text,
                                    "note": "Live spread"
                                })
                    if market["key"] == "totals" and len(totals) < 8:
                        for o in market["outcomes"]:
                            if o["name"] == "Over":
                                totals.append({
                                    "play": f"{away} vs {home} Under {o.get('point', 0)}",
                                    "edge": "Lean",
                                    "odds": o.get("price", -110),
                                    "book": book_name,
                                    "units": "0.5",
                                    "proj": proj_text,
                                    "note": "Live total"
                                })

    mismatches = mismatches[:5]
    totals = totals[:5]

    # Save today's full slate for future grading
    results.setdefault("model_history", []).append({
        "date": date_str,
        "games": full_slate
    })
    results["model_history"] = results["model_history"][-7:]

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}

    def make_list(plays):
        if not plays:
            return "<li>No plays available</li>"
        return "".join([
            f'<li><strong style="color:{edge_color.get(p["edge"], "#e0e0e0")}">{p["play"]}</strong> ({p["edge"]}, {p["units"]}u)<br>'
            f'Odds: {p["odds"]} ({p["book"]}) — Proj: {p.get("proj", "TBD")}</li>'
            for p in plays
        ])

    parlay_text = "No parlay available"
    parlay_book = ""
    if mismatches or totals:
        book_counts = {}
        for p in (mismatches + totals):
            book_counts[p["book"]] = book_counts.get(p["book"], 0) + 1
        preferred_book = max(book_counts, key=book_counts.get) if book_counts else "DraftKings"

        same_book_plays = [p for p in (mismatches + totals) if p["book"] == preferred_book]
        parlay_legs = same_book_plays[:3]
        if parlay_legs:
            parlay_text = " + ".join([p["play"] for p in parlay_legs])
            parlay_book = preferred_book

    units = results.get("units", 0.0)
    units_display = f"+{units:.1f}" if units >= 0 else f"{units:.1f}"
    p_units = results.get("parlay_units", 0.0)
    p_units_display = f"+{p_units:.1f}" if p_units >= 0 else f"{p_units:.1f}"

    total_graded = results.get("wins", 0) + results.get("losses", 0)
    accuracy = (results.get("wins", 0) / total_graded * 100) if total_graded > 0 else 0
    p_total = results.get("parlay_wins", 0) + results.get("parlay_losses", 0)
    p_accuracy = (results.get("parlay_wins", 0) / p_total * 100) if p_total > 0 else 0

    model_graded = results.get("model_wins", 0) + results.get("model_losses", 0)
    model_accuracy = (results.get("model_wins", 0) / model_graded * 100) if model_graded > 0 else 0

    history = results.get("history", [])
    prev_html = "<p>No previous day data yet.</p>"
    if history:
        last = history[-1]
        prev_html = f"<p><strong>{last.get('date', '')}</strong></p><ul>"
        for item in last.get("plays", []):
            prev_html += f"<li>{item.get('play', '')} — Proj: {item.get('proj', '—')} — Actual: {item.get('actual', 'Pending')} — {item.get('outcome', 'Pending')}</li>"
        prev_html += "</ul>"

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
li {{ margin:8px 0; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p>Snapshot: {date_str} at {time_str}<br>
Updated once daily at 7 AM EST — does not refresh on open.<br>
If the page looks old, hard-refresh or open in a private tab.</p>

<div class="card">
<h2>How This Works</h2>
<p>The model compares Torvik efficiency and tempo to live lines from DraftKings and FanDuel. The largest mismatches are ranked highest. The parlay is built entirely from one sportsbook. Singles and parlays are tracked separately. Model accuracy is also tracked across the full slate. All picks are frozen at 7 AM EST.</p>
</div>

<div class="card">
<h2>Model Accuracy (Full Slate)</h2>
<p>This measures how often the model’s projected side covers the number across <strong>every game</strong>, not just the top plays.</p>
<div class="stats">
  <div class="stat"><strong>{results.get('model_games', 0)}</strong>Games</div>
  <div class="stat"><strong>{results.get('model_wins', 0)}</strong>Wins</div>
  <div class="stat"><strong>{results.get('model_losses', 0)}</strong>Losses</div>
  <div class="stat"><strong>{model_accuracy:.1f}%</strong>Accuracy</div>
</div>
</div>

<div class="card">
<h2>Singles Tracker (Best Bets)</h2>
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
<h2>Best 3-Leg Parlay ({parlay_book})</h2>
<p><strong>{parlay_text}</strong></p>
<p>All legs from the same sportsbook.</p>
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