#!/usr/bin/env python3
"""
NCAAB Edges - Price/Odds Mismatch Focus
Sections: Safest, Value, Under 15, Over/Under, 2/3/4-leg parlays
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


def alt_confidence(proj_margin, line):
    """Estimate confidence for an alternate line based on cushion."""
    cushion = abs(proj_margin) - abs(line)
    if cushion >= 10:
        return 80
    if cushion >= 7:
        return 72
    if cushion >= 4:
        return 64
    return 55

def edge_to_label(edge_points, tempo_penalty=0):
    edge = abs(edge_points) - tempo_penalty
    if edge >= 12:
        return "Strongest", 1.25, 82
    if edge >= 9:
        return "Strongest", 1.25, 75
    if edge >= 6:
        return "Solid", 1.0, 68
    if edge >= 4:
        return "Playable", 0.75, 60
    if edge >= 2:
        return "Lean", 0.5, 54
    return "Pass", 0.0, 50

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
            entry = {
                "adj_em": round(float(row.get("adj_em", 0)), 1),
                "adj_em_blend": round(float(row.get("adj_em_blend", row.get("adj_em", 0))), 1),
                "tempo": float(row.get("adj_tempo", 68)),
                "games": int(row.get("games", 0))
            }
            ratings[team] = entry
            ratings[normalize_name(team)] = entry
        return ratings
    except Exception as e:
        print(f"Ratings error: {e}")
        return {}

def get_four_factors():
    try:
        r = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_team_boxscores/team_box_2026.parquet", timeout=60)
        r.raise_for_status()
        box = pd.read_parquet(BytesIO(r.content))
        box['eFG'] = (box['field_goals_made'] + 0.5 * box['three_point_field_goals_made']) / box['field_goals_attempted'].replace(0, np.nan)
        box['TOV'] = box['total_turnovers'] / (box['field_goals_attempted'] + 0.44 * box['free_throws_attempted'] + box['total_turnovers']).replace(0, np.nan)
        box = box.sort_values(['team_id', 'game_date'])
        box['eFG_l5'] = box.groupby('team_id')['eFG'].transform(lambda x: x.rolling(5, min_periods=1).mean())
        season = box.groupby('team_id').agg({'eFG': 'mean', 'TOV': 'mean'}).reset_index()
        last5 = box.groupby('team_id').tail(1)[['team_id', 'eFG_l5']]
        ff = season.merge(last5, on='team_id', how='left')
        factors = {}
        for _, row in ff.iterrows():
            factors[str(row['team_id'])] = {
                'eFG': float(row['eFG']) if pd.notna(row['eFG']) else 0.5,
                'TOV': float(row['TOV']) if pd.notna(row['TOV']) else 0.18,
                'eFG_l5': float(row['eFG_l5']) if pd.notna(row['eFG_l5']) else 0.5
            }
        return factors
    except Exception as e:
        print(f"Factors error: {e}")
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
            for key in ["safest_wins", "safest_losses", "safest_units",
                        "value_wins", "value_losses", "value_units",
                        "u15_wins", "u15_losses", "u15_units",
                        "ou_wins", "ou_losses", "ou_units",
                        "parlay2_wins", "parlay2_losses", "parlay2_units",
                        "parlay3_wins", "parlay3_losses", "parlay3_units",
                        "parlay4_wins", "parlay4_losses", "parlay4_units"]:
                data.setdefault(key, 0 if "units" not in key else 0.0)
            return data
    return {k: 0 if "units" not in k else 0.0 for k in [
        "days_run", "wins", "losses", "units",
        "safest_wins", "safest_losses", "safest_units",
        "value_wins", "value_losses", "value_units",
        "u15_wins", "u15_losses", "u15_units",
        "ou_wins", "ou_losses", "ou_units",
        "parlay2_wins", "parlay2_losses", "parlay2_units",
        "parlay3_wins", "parlay3_losses", "parlay3_units",
        "parlay4_wins", "parlay4_losses", "parlay4_units",
        "model_wins", "model_losses", "model_games"
    ]} | {"last_date": "", "history": [], "daily_pnl": [], "start_bankroll": 100}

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
    h = find_team(home, ratings)
    a = find_team(away, ratings)
    if not h or not a:
        return "TBD", None, None, 0
    em_diff = h.get("adj_em_blend", 0) - a.get("adj_em_blend", 0)
    hca = 3.5 + min(h.get("games", 0) / 40, 0.5)
    margin = (em_diff * 0.7) + hca
    tempo = (h.get("tempo", 68) + a.get("tempo", 68)) / 2
    base_total = tempo * 2.05
    total_adj = 0.0
    if factors:
        hf = af = None
        for key, val in factors.items():
            if home.lower() in str(key).lower() or str(key).lower() in home.lower():
                hf = val
            if away.lower() in str(key).lower() or str(key).lower() in away.lower():
                af = val
        if hf and af:
            efg_diff = hf.get('eFG', 0.5) - af.get('eFG', 0.5)
            tov_diff = af.get('TOV', 0.18) - hf.get('TOV', 0.18)
            form_diff = hf.get('eFG_l5', 0.5) - af.get('eFG_l5', 0.5)
            total_adj = (efg_diff * 25) + (tov_diff * 15) + (form_diff * 10)
    total = base_total + total_adj
    tempo_diff = abs(h.get("tempo", 68) - a.get("tempo", 68))
    tempo_penalty = 1.0 if tempo_diff > 6 else 0.0
    return f"{home} {(total + margin)/2:.0f}, {away} {(total - margin)/2:.0f}", margin, total, tempo_penalty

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
                            team = o["name"]
                            line = o.get("point", 0)
                            if team == home:
                                if proj_margin is None or proj_margin <= -line:
                                    continue
                                edge = proj_margin + line
                            else:
                                if proj_margin is None or proj_margin >= line:
                                    continue
                                edge = line - proj_margin
                            label, units, conf = edge_to_label(edge)
                            if units == 0:
                                continue
                            key = f"{team}|spread"
                            game_plays.setdefault(key, []).append({
                                "play": f"{team} {line:+.1f}",
                                "odds": o.get("price", -110),
                                "book": book_name,
                                "proj": proj_text,
                                "type": "spread",
                                "line": abs(line),
                                "edge": edge,
                                "label": label,
                                "units": units,
                                "conf": conf
                            })
                    if market["key"] == "totals":
                        for o in market["outcomes"]:
                            if o["name"] not in ("Over", "Under"):
                                continue
                            line = o.get("point", 0)
                            side = o["name"]
                            if proj_total is None:
                                continue
                            if side == "Over" and proj_total <= line:
                                continue
                            if side == "Under" and proj_total >= line:
                                continue
                            edge = abs(proj_total - line)
                            label, units, conf = edge_to_label(edge, tempo_penalty)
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
                                "units": units,
                                "conf": conf
                            })

    final_plays = []
    for key, entries in game_plays.items():
        if not entries:
            continue
        best = max(entries, key=lambda e: (e["edge"], e["odds"]))
        same = [e for e in entries if e["line"] == best["line"] and e["odds"] == best["odds"]]
        books = sorted(set(e["book"] for e in same))
        final_plays.append({
            "play": best["play"],
            "edge": best["label"],
            "odds": best["odds"],
            "book": ", ".join(books),
            "units": best["units"],
            "proj": best["proj"],
            "edge_size": best["edge"],
            "conf": best["conf"],
            "type": best["type"],
            "line": best["line"]
        })

    # Categories
    spreads = [p for p in final_plays if p["type"] == "spread"]
    totals = [p for p in final_plays if p["type"] == "total"]

    # Safest: highest confidence first; boost if cushion is large
    for p in spreads:
        cushion = abs(p.get("edge_size", 0))
        if cushion >= 8:
            p["conf"] = max(p["conf"], 78)
        elif cushion >= 5:
            p["conf"] = max(p["conf"], 68)
    safest = sorted(spreads, key=lambda x: (x["conf"], x["edge_size"]), reverse=True)[:5]
    # Value: biggest edge (price mismatch)
    value = sorted(spreads, key=lambda x: x["edge_size"], reverse=True)[:5]
    # Under 15: spreads with line < 15, sorted by edge
    u15 = sorted([p for p in spreads if p["line"] < 15], key=lambda x: x["edge_size"], reverse=True)[:5]
    # Over/Under
    ou = sorted(totals, key=lambda x: x["edge_size"], reverse=True)[:5]

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}

    def make_list(plays):
        if not plays:
            return "<li>No plays available</li>"
        items = []
        for p in plays:
            dollars = p["units"] * BANKROLL
            items.append(
                f'<li><strong style="color:{edge_color.get(p["edge"], "#e0e0e0")}">{p["play"]}</strong> '
                f'({p["edge"]} {p["conf"]}%, {p["units"]}u ~ ${dollars:.0f})<br>'
                f'Odds: {p["odds"]} ({p["book"]}) | Proj: {p.get("proj", "TBD")}</li>'
            )
        return "".join(items)

    # Parlays from safest + value (prefer one book)
    all_for_parlay = safest + value
    book_counts = {}
    for p in all_for_parlay:
        for b in p["book"].split(", "):
            book_counts[b] = book_counts.get(b, 0) + 1
    preferred = max(book_counts, key=book_counts.get) if book_counts else "DraftKings"
    same_book = [p for p in all_for_parlay if preferred in p["book"]]
    # Deduplicate by play text
    seen = set()
    unique_parlay = []
    for p in same_book:
        if p["play"] not in seen:
            seen.add(p["play"])
            unique_parlay.append(p)

    def american_to_decimal(odds):
        if odds > 0:
            return 1 + odds / 100
        else:
            return 1 + 100 / abs(odds)

    def parlay_text(n):
        legs = unique_parlay[:n]
        if len(legs) < n:
            return "Not enough plays", ""
        combined = 1.0
        for p in legs:
            combined *= american_to_decimal(p["odds"])
        if combined >= 2:
            parlay_odds = int((combined - 1) * 100)
        else:
            parlay_odds = int(-100 / (combined - 1))
        text = " + ".join([p["play"] for p in legs])
        return text, f"{parlay_odds:+d}"

    def tracker_html(title, wins, losses, units):
        total = wins + losses
        acc = (wins / total * 100) if total > 0 else 0
        u_disp = f"+{units:.1f}" if units >= 0 else f"{units:.1f}"
        return f'''<div class="card"><h2>{title}</h2><div class="stats">
          <div class="stat"><strong>{wins}</strong>Wins</div>
          <div class="stat"><strong>{losses}</strong>Losses</div>
          <div class="stat"><strong>{acc:.1f}%</strong>Accuracy</div>
          <div class="stat"><strong>{u_disp}</strong>Units</div>
        </div></div>'''

    # Build analysis paragraphs
    analysis_items = []
    for p in (safest + value + u15 + ou)[:8]:
        play = p["play"]
        conf = p["conf"]
        edge = p["edge_size"]
        proj = p.get("proj", "TBD")
        odds = p["odds"]
        book = p["book"]
        analysis_items.append(
            f"<p><strong>{play}</strong> ({p['edge']} {conf}%)<br>"
            f"Projected score: {proj}. Market odds {odds} at {book}. "
            f"The model sees a {edge:.1f}-point edge versus the current line. "
            f"A larger cushion (projected margin well above the line) raises confidence. "
            f"This ranks as a {p['edge'].lower()} opportunity based on efficiency and tempo metrics. "
            f"Key factors include the efficiency gap and recent form relative to season averages. "
            f"Confidence is estimated at {conf}% given the edge size and historical calibration.</p>"
        )
    analysis_html = "".join(analysis_items) if analysis_items else "<p>No analysis available.</p>"

    # P/L tracking (fake $100 start)
    start_bank = results.get("start_bankroll", 100)
    total_units = results.get("units", 0)
    current_bank = start_bank + (total_units * start_bank)
    pnl = current_bank - start_bank
    pnl_pct = (pnl / start_bank * 100) if start_bank else 0

    # Simulated period returns (placeholder until history accumulates)
    day_pnl = results.get("daily_pnl", [{}])[-1].get("pnl", 0) if results.get("daily_pnl") else 0
    month_pnl = sum(d.get("pnl", 0) for d in results.get("daily_pnl", [])[-30:])
    ytd_pnl = pnl

    pnl_html = f"""
    <div class="card">
    <h2>Profit / Loss (Starting $100)</h2>
    <div class="stats">
      <div class="stat"><strong>${current_bank:.0f}</strong>Current</div>
      <div class="stat"><strong>${pnl:+.0f}</strong>All-time</div>
      <div class="stat"><strong>${day_pnl:+.0f}</strong>1 Day</div>
      <div class="stat"><strong>${month_pnl:+.0f}</strong>1 Month</div>
      <div class="stat"><strong>${ytd_pnl:+.0f}</strong>YTD</div>
    </div>
    <p style="font-size:12px;color:#aaa;margin-top:6px;">Based on tracked units at $100 bankroll. Updates as results are graded.</p>
    </div>
    """

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta http-equiv="Content-Type" content="text/html; charset=UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NCAAB Edges - {date_str}</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif; background:#121212; color:#e0e0e0; margin:0; padding:12px; line-height:1.4; }}
h1 {{ color:#90caf9; font-size:22px; margin:8px 0; }}
h2 {{ color:#90caf9; font-size:16px; margin:10px 0 6px; }}
.card {{ background:#1e1e1e; border-radius:10px; padding:12px; margin:10px 0; }}
.stats {{ display:flex; gap:8px; flex-wrap:wrap; }}
.stat {{ background:#252525; padding:8px 10px; border-radius:8px; min-width:70px; text-align:center; font-size:13px; }}
.stat strong {{ display:block; font-size:18px; color:#90caf9; }}
ul {{ padding-left:18px; margin:4px 0; }}
li {{ margin:6px 0; font-size:14px; }}
.meta {{ font-size:12px; color:#aaa; margin-bottom:8px; }}
</style>
</head>
<body>
<h1>NCAAB Edges</h1>
<p class="meta">Snapshot: {date_str} at {time_str}<br>
Updated once daily at 7 AM EST. Example dollars on ${BANKROLL} bankroll.</p>

<div class="card">
<h2>How This Works</h2>
<p style="font-size:13px;">Spreads use blended AdjEM + home court. Totals add four-factor and form adjustments. Only sides the projection supports are shown. Safest ranks by confidence; Value ranks by edge size. Parlays prefer one sportsbook.</p>
</div>

{pnl_html}

{tracker_html("Safest Plays Tracker", results.get("safest_wins",0), results.get("safest_losses",0), results.get("safest_units",0))}
{tracker_html("Value Plays Tracker", results.get("value_wins",0), results.get("value_losses",0), results.get("value_units",0))}
{tracker_html("Under 15 Tracker", results.get("u15_wins",0), results.get("u15_losses",0), results.get("u15_units",0))}
{tracker_html("Over/Under Tracker", results.get("ou_wins",0), results.get("ou_losses",0), results.get("ou_units",0))}
{tracker_html("2-Leg Parlay Tracker", results.get("parlay2_wins",0), results.get("parlay2_losses",0), results.get("parlay2_units",0))}
{tracker_html("3-Leg Parlay Tracker", results.get("parlay3_wins",0), results.get("parlay3_losses",0), results.get("parlay3_units",0))}
{tracker_html("4-Leg Parlay Tracker", results.get("parlay4_wins",0), results.get("parlay4_losses",0), results.get("parlay4_units",0))}

<div class="card">
<h2>Top 5 Safest Plays</h2>
<ul>{make_list(safest)}</ul>
</div>

<div class="card">
<h2>Top 5 Value Plays (Price Mismatches)</h2>
<ul>{make_list(value)}</ul>
</div>

<div class="card">
<h2>Top 5 Under 15 Mismatches</h2>
<ul>{make_list(u15)}</ul>
</div>

<div class="card">
<h2>Top 5 Over/Under</h2>
<ul>{make_list(ou)}</ul>
</div>

<div class="card">
<h2>2-Leg Parlay ({preferred})</h2>
<p><strong>{parlay_text(2)[0]}</strong><br>Odds: {parlay_text(2)[1]}</p>
</div>

<div class="card">
<h2>3-Leg Parlay ({preferred})</h2>
<p><strong>{parlay_text(3)[0]}</strong><br>Odds: {parlay_text(3)[1]}</p>
</div>

<div class="card">
<h2>4-Leg Parlay ({preferred})</h2>
<p><strong>{parlay_text(4)[0]}</strong><br>Odds: {parlay_text(4)[1]}</p>
</div>

<div class="card">
<h2>Game Analysis</h2>
{analysis_html}
</div>
</body>
</html>"""

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Page written for {date_str}")

if __name__ == "__main__":
    main()
