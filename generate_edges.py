#!/usr/bin/env python3
"""
NCAAB Edges page
- Spreads: current linear model (AdjEM blend + home court)
- Totals: improved projection using tempo + four-factor and form adjustments
- DraftKings + FanDuel best-odds selection
"""
import requests
import pytz
from datetime import datetime
from io import BytesIO
import json
import os
import re
import pandas as pd
import numpy as np

ODDS_API_KEY = os.getenv("ODDS_API_KEY", "")
ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds"
BANKROLL = 100

def normalize_name(name):
    if not name:
        return ""
    name = name.lower().strip()
    name = re.sub(r"[^a-z0-9\s]", "", name)
    name = name.replace("state", "st").replace("st.", "st")
    name = name.replace("university", "").replace("college", "")
    mascots = ["seahawks", "colonials", "huskies", "lobos", "highlanders", "bobcats",
               "hoyas", "broncos", "golden eagles", "bulldogs", "wildcats", "eagles",
               "tigers", "bears", "cardinals", "panthers", "rams", "owls", "hawks"]
    for m in mascots:
        if name.endswith(" " + m):
            name = name[:-(len(m)+1)].strip()
            break
    return " ".join(name.split())

def edge_to_label_units(edge_points, tempo_penalty=0):
    edge = abs(edge_points) - tempo_penalty
    if edge >= 8:
        return "Strongest", 1.25
    if edge >= 5:
        return "Solid", 1.0
    if edge >= 3:
        return "Playable", 0.75
    if edge >= 1:
        return "Lean", 0.5
    return "Pass", 0.0

def get_sportsdataverse_ratings():
    try:
        r = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/mbb_ratings/mbb_ratings_2026.parquet", timeout=30)
        r.raise_for_status()
        ratings_df = pd.read_parquet(BytesIO(r.content))

        r2 = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/mbb_groups/mbb_team_group_seasons.parquet", timeout=30)
        r2.raise_for_status()
        names_df = pd.read_parquet(BytesIO(r2.content))
        names_df = names_df[names_df["season"] == 2026][["team_id", "team_name"]].drop_duplicates()

        merged = ratings_df.merge(names_df, on="team_id", how="left")
        ratings = {}
        for _, row in merged.iterrows():
            team = str(row.get("team_name", "")).strip()
            if not team or team == "nan":
                continue
            adj_em = float(row.get("adj_em", 0))
            adj_em_blend = float(row.get("adj_em_blend", adj_em))
            entry = {
                "adj_em": round(adj_em, 1),
                "adj_em_blend": round(adj_em_blend, 1),
                "tempo": float(row.get("adj_tempo", 68)),
                "games": int(row.get("games", 0))
            }
            ratings[team] = entry
            ratings[normalize_name(team)] = entry
        print(f"Loaded {len(ratings)} SportsDataverse teams")
        return ratings
    except Exception as e:
        print(f"SportsDataverse error: {e}")
        return {}

def get_four_factors():
    """Load current-season four factors and recent form from team box scores."""
    try:
        r = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_team_boxscores/team_box_2026.parquet", timeout=60)
        r.raise_for_status()
        box = pd.read_parquet(BytesIO(r.content))
        box['eFG'] = (box['field_goals_made'] + 0.5 * box['three_point_field_goals_made']) / box['field_goals_attempted'].replace(0, np.nan)
        box['TOV'] = box['total_turnovers'] / (box['field_goals_attempted'] + 0.44 * box['free_throws_attempted'] + box['total_turnovers']).replace(0, np.nan)
        box['ORB'] = box['offensive_rebounds'] / (box['offensive_rebounds'] + box['defensive_rebounds']).replace(0, np.nan)
        box['FTR'] = box['free_throws_attempted'] / box['field_goals_attempted'].replace(0, np.nan)

        season = box.groupby('team_id').agg({
            'eFG': 'mean', 'TOV': 'mean', 'ORB': 'mean', 'FTR': 'mean'
        }).reset_index()

        # Last-5 form
        box = box.sort_values(['team_id', 'game_date'])
        box['eFG_l5'] = box.groupby('team_id')['eFG'].transform(lambda x: x.rolling(5, min_periods=1).mean())
        last5 = box.groupby('team_id').tail(1)[['team_id', 'eFG_l5']]

        ff = season.merge(last5, on='team_id', how='left')
        factors = {}
        for _, row in ff.iterrows():
            tid = str(row['team_id'])
            factors[tid] = {
                'eFG': float(row['eFG']) if pd.notna(row['eFG']) else 0.5,
                'TOV': float(row['TOV']) if pd.notna(row['TOV']) else 0.18,
                'ORB': float(row['ORB']) if pd.notna(row['ORB']) else 0.28,
                'FTR': float(row['FTR']) if pd.notna(row['FTR']) else 0.30,
                'eFG_l5': float(row['eFG_l5']) if pd.notna(row['eFG_l5']) else 0.5
            }
        print(f"Loaded four factors for {len(factors)} teams")
        return factors
    except Exception as e:
        print(f"Four factors error: {e}")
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
            for key in ["parlay_wins", "parlay_losses", "parlay_units", "model_wins", "model_losses", "model_games"]:
                data.setdefault(key, 0 if "units" not in key else 0.0)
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

def find_team(name, ratings):
    if not name or not ratings:
        return None
    if name in ratings:
        return ratings[name]
    norm = normalize_name(name)
    if norm in ratings:
        return ratings[norm]
    first = norm.split()[0] if norm.split() else ""
    if first and first in ratings:
        return ratings[first]
    for key, val in ratings.items():
        knorm = normalize_name(key)
        if norm and knorm and (norm in knorm or knorm in norm):
            return val
    return None

def project_score(home, away, ratings, factors=None):
    """Spreads use linear model. Totals use tempo + four-factor/form adjustment."""
    h = find_team(home, ratings)
    a = find_team(away, ratings)
    if not h or not a:
        return "TBD", None, None, 0

    # --- SPREAD (unchanged linear model) ---
    em_diff = h.get("adj_em_blend", h.get("adj_em", 0)) - a.get("adj_em_blend", a.get("adj_em", 0))
    home_games = h.get("games", 0)
    hca = 3.5 + min(home_games / 40, 0.5)
    margin = (em_diff * 0.7) + hca

    # --- TOTAL (improved) ---
    tempo = (h.get("tempo", 68) + a.get("tempo", 68)) / 2
    base_total = tempo * 2.05

    # Four-factor and form adjustment (from backtest: ~1.9 pt improvement)
    total_adj = 0.0
    if factors:
        # Look up by team name (factors keyed by team_id; fall back to name match)
        hf = None
        af = None
        for key, val in factors.items():
            if home.lower() in key.lower() or key.lower() in home.lower():
                hf = val
            if away.lower() in key.lower() or key.lower() in away.lower():
                af = val
        if hf and af:
            efg_diff = hf.get('eFG', 0.5) - af.get('eFG', 0.5)
            tov_diff = af.get('TOV', 0.18) - hf.get('TOV', 0.18)  # lower TOV is better
            form_diff = hf.get('eFG_l5', 0.5) - af.get('eFG_l5', 0.5)
            # Weights calibrated from backtest direction
            total_adj = (efg_diff * 25) + (tov_diff * 15) + (form_diff * 10)

    total = base_total + total_adj

    # Tempo mismatch penalty for confidence
    tempo_diff = abs(h.get("tempo", 68) - a.get("tempo", 68))
    tempo_penalty = 1.0 if tempo_diff > 6 else 0.0

    home_score = (total + margin) / 2
    away_score = (total - margin) / 2
    return f"{home} {home_score:.0f}, {away} {away_score:.0f}", margin, total, tempo_penalty

def best_odds(entries):
    if not entries:
        return None
    return max(entries, key=lambda e: e["odds"])

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")

    ratings = get_sportsdataverse_ratings()
    factors = get_four_factors()
    odds = get_odds()
    results = load_results()

    game_plays = {}

    if odds:
        for game in odds:
            home = game.get("home_team", "")
            away = game.get("away_team", "")
            proj_text, proj_margin, proj_total, tempo_penalty = project_score(home, away, ratings, factors)

            for book in game.get("bookmakers", []):
                book_key = book.get("key", "").lower()
                book_name = "DraftKings" if book_key == "draftkings" else "FanDuel" if book_key == "fanduel" else book_key.title()

                for market in book.get("markets", []):
                    if market["key"] == "spreads":
                        for o in market["outcomes"]:
                            if o["name"] == home:
                                line = o.get("point", 0)
                                edge = abs((proj_margin or 0) - line)
                                label, units = edge_to_label_units(edge)
                                if units == 0:
                                    continue
                                key = f"{home}|spread"
                                game_plays.setdefault(key, []).append({
                                    "play": f"{home} {line:+.1f}",
                                    "odds": o.get("price", -110),
                                    "book": book_name,
                                    "proj": proj_text,
                                    "type": "spread",
                                    "line": line,
                                    "edge": edge,
                                    "label": label,
                                    "units": units
                                })
                    if market["key"] == "totals":
                        for o in market["outcomes"]:
                            if o["name"] in ("Over", "Under"):
                                line = o.get("point", 0)
                                side = o["name"]
                                if proj_total is None:
                                    continue
                                if side == "Over" and proj_total <= line:
                                    continue
                                if side == "Under" and proj_total >= line:
                                    continue
                                edge = abs(proj_total - line)
                                label, units = edge_to_label_units(edge, tempo_penalty)
                                if units == 0:
                                    continue
                                key = f"{away} vs {home}|total|{side}"
                                game_plays.setdefault(key, []).append({
                                    "play": f"{away} vs {home} {side} {line}",
                                    "odds": o.get("price", -110),
                                    "book": book_name,
                                    "proj": proj_text,
                                    "type": "total",
                                    "line": line,
                                    "edge": edge,
                                    "label": label,
                                    "units": units
                                })

    final_plays = []
    for key, entries in game_plays.items():
        if not entries:
            continue
        by_line = {}
        for e in entries:
            by_line.setdefault(e["line"], []).append(e)
        for line, line_entries in by_line.items():
            best = best_odds(line_entries)
            same_odds = [e for e in line_entries if e["odds"] == best["odds"]]
            books = sorted(set(e["book"] for e in same_odds))
            final_plays.append({
                "play": best["play"],
                "edge": best["label"],
                "odds": best["odds"],
                "book": ", ".join(books),
                "units": best["units"],
                "proj": best["proj"],
                "edge_size": best["edge"]
            })

    final_plays.sort(key=lambda x: x["edge_size"], reverse=True)

    mismatches = [p for p in final_plays if "Under" not in p["play"] and "Over" not in p["play"]][:5]
    totals = [p for p in final_plays if "Under" in p["play"] or "Over" in p["play"]][:5]

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}

    def make_list(plays):
        if not plays:
            return "<li>No plays available</li>"
        items = []
        for p in plays:
            dollars = p["units"] * BANKROLL
            items.append(
                f'<li><strong style="color:{edge_color.get(p["edge"], "#e0e0e0")}">{p["play"]}</strong> ({p["edge"]}, {p["units"]}u â ${dollars:.0f})<br>'
                f'Odds: {p["odds"]} ({p["book"]}) â Proj: {p.get("proj", "TBD")}</li>'
            )
        return "".join(items)

    parlay_text = "No parlay available"
    parlay_book = ""
    if final_plays:
        book_counts = {}
        for p in final_plays:
            for b in p["book"].split(", "):
                book_counts[b] = book_counts.get(b, 0) + 1
        preferred_book = max(book_counts, key=book_counts.get) if book_counts else "DraftKings"
        same_book = [p for p in final_plays if preferred_book in p["book"]]
        parlay_legs = same_book[:3]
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
            prev_html += f"<li>{item.get('play', '')} â Proj: {item.get('proj', 'â')} â Actual: {item.get('actual', 'Pending')} â {item.get('outcome', 'Pending')}</li>"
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
Updated once daily at 7 AM EST â does not refresh on open.<br>
If the page looks old, hard-refresh or open in a private tab.<br>
Example dollars based on a ${BANKROLL} bankroll.</p>

<div class="card">
<h2>How This Works</h2>
<p>Spreads use the linear efficiency model (blended AdjEM + home court). Totals use an improved projection that adds four-factor and recent-form adjustments on top of tempo. When books differ, only the best odds are shown. The parlay prefers the highest-edge legs from one sportsbook. All picks are frozen at 7 AM EST.</p>
</div>

<div class="card">
<h2>Model Accuracy (Full Slate)</h2>
<p>This measures how often the modelâs projected side covers the number across <strong>every game</strong>, not just the top plays.</p>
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
<p>Highest-edge legs from the same sportsbook.</p>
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
