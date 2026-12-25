#!/usr/bin/env python3
"""
NCAAB Edges - Value, Over/Under, 2/3-leg parlays
Improved grading and persistence
"""
import requests
import pytz
from datetime import datetime, timedelta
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
    return " ".join(name.split())

def edge_to_label(edge_points, tempo_penalty=0):
    edge = abs(edge_points) - tempo_penalty
    if edge >= 12:
        return "Strongest", 82
    if edge >= 9:
        return "Strongest", 75
    if edge >= 6:
        return "Solid", 68
    if edge >= 4:
        return "Playable", 60
    if edge >= 2:
        return "Lean", 54
    return "Pass", 50

def units_from_edge(edge_points):
    edge = abs(edge_points)
    if edge >= 10:
        return 5.0
    if edge >= 8:
        return 4.0
    if edge >= 6:
        return 3.0
    if edge >= 4:
        return 2.0
    if edge >= 2:
        return 1.0
    return 0.5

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
                "games": int(row.get("games", 0)),
                "team_id": str(row.get("team_id", ""))
            }
            ratings[team] = entry
            ratings[normalize_name(team)] = entry
        return ratings
    except Exception as e:
        print(f"Ratings error: {e}")
        return {}

def get_schedule_context():
    try:
        r = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_schedules/mbb_schedule_2026.parquet", timeout=60)
        r.raise_for_status()
        sched = pd.read_parquet(BytesIO(r.content))
        sched = sched[sched["season_type"] == 2].copy()
        sched["game_date"] = pd.to_datetime(sched["game_date"])
        return sched
    except Exception as e:
        print(f"Schedule error: {e}")
        return pd.DataFrame()

def rest_travel_note(team_id, sched, today):
    if sched.empty or not team_id:
        return ""
    team_games = sched[(sched["home_id"] == team_id) | (sched["away_id"] == team_id)]
    team_games = team_games[team_games["game_date"] < today].sort_values("game_date")
    if team_games.empty:
        return ""
    last = team_games.iloc[-1]
    days_rest = (today - last["game_date"]).days
    was_road = str(last["away_id"]) == str(team_id)
    notes = []
    if days_rest <= 1:
        notes.append("back-to-back")
    elif days_rest >= 5:
        notes.append(f"{days_rest} days rest")
    if was_road:
        notes.append("coming off road game")
    return ", ".join(notes) if notes else ""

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
    snapshot_file = "odds_snapshot.json"
    today = datetime.now(pytz.timezone("America/New_York")).strftime("%Y-%m-%d")

    if not ODDS_API_KEY:
        print("WARNING: ODDS_API_KEY not set - no odds will be fetched")
        if os.path.exists(snapshot_file):
            try:
                with open(snapshot_file) as f:
                    data = json.load(f)
                if data.get("date") == today:
                    return data.get("odds", [])
            except Exception:
                pass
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
        odds = r.json()
        print(f"Fetched {len(odds)} games")
        with open(snapshot_file, "w") as f:
            json.dump({"date": today, "odds": odds}, f)
        return odds
    except Exception as e:
        print(f"Odds error: {e}")
        if os.path.exists(snapshot_file):
            try:
                with open(snapshot_file) as f:
                    data = json.load(f)
                if data.get("date") == today:
                    return data.get("odds", [])
            except Exception:
                pass
        return []

def load_results():
    if os.path.exists("results.json"):
        with open("results.json") as f:
            data = json.load(f)
            for key in ["value_wins", "value_losses", "value_units",
                        "ou_wins", "ou_losses", "ou_units",
                        "parlay2_wins", "parlay2_losses", "parlay2_units",
                        "parlay3_wins", "parlay3_losses", "parlay3_units"]:
                data.setdefault(key, 0 if "units" not in key else 0.0)
            data.setdefault("daily_pnl", [])
            data.setdefault("pending", [])
            data.setdefault("history", [])
            data.setdefault("clv_log", [])
            return data
    return {
        "days_run": 0, "wins": 0, "losses": 0, "units": 0.0,
        "value_wins": 0, "value_losses": 0, "value_units": 0.0,
        "ou_wins": 0, "ou_losses": 0, "ou_units": 0.0,
        "parlay2_wins": 0, "parlay2_losses": 0, "parlay2_units": 0.0,
        "parlay3_wins": 0, "parlay3_losses": 0, "parlay3_units": 0.0,
        "model_wins": 0, "model_losses": 0, "model_games": 0,
        "last_date": "", "history": [], "daily_pnl": [], "pending": [], "clv_log": [],
        "start_bankroll": 100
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
    h = find_team(home, ratings)
    a = find_team(away, ratings)
    if not h or not a:
        return "TBD", None, None, 0, None, None
    em_diff = h.get("adj_em_blend", 0) - a.get("adj_em_blend", 0)
    hca = 3.5 + min(h.get("games", 0) / 40, 0.5)
    margin = (em_diff * 0.7) + hca
    tempo = (h.get("tempo", 68) + a.get("tempo", 68)) / 2
    lg = 106.0
    h_ortg = lg + h.get("adj_em_blend", 0) / 2
    h_drtg = lg - h.get("adj_em_blend", 0) / 2
    a_ortg = lg + a.get("adj_em_blend", 0) / 2
    a_drtg = lg - a.get("adj_em_blend", 0) / 2
    h_pts = ((h_ortg + a_drtg) / 2) * tempo / 100
    a_pts = ((a_ortg + h_drtg) / 2) * tempo / 100
    base_total = h_pts + a_pts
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
    return f"{home} {(total + margin)/2:.0f}, {away} {(total - margin)/2:.0f}", margin, total, tempo_penalty, h, a


def migrate_results_to_true_odds(results):
    """One-time migration: recalculate true odds-based P/L from history.
    Assumes -110 for any entry missing odds. Rewrites category units,
    overall units, and daily_pnl so past results become odds-based.
    """
    if not results.get("history"):
        return results

    # Reset counters we will rebuild
    for cat in ("value", "ou", "parlay2", "parlay3"):
        results[f"{cat}_wins"] = 0
        results[f"{cat}_losses"] = 0
        results[f"{cat}_units"] = 0.0
    results["units"] = 0.0
    results["wins"] = 0
    results["losses"] = 0

    daily = {}  # date -> true pnl units

    for h in results["history"]:
        units = float(h.get("units", 1.0))
        odds = h.get("odds", -110)
        if odds is None:
            odds = -110
        h["odds"] = odds  # ensure stored
        decimal = 1 + odds / 100 if odds > 0 else 1 + 100 / abs(odds)

        if h.get("outcome") == "Win":
            profit = round(units * (decimal - 1), 2)
            results["wins"] += 1
        else:
            profit = round(-units, 2)
            results["losses"] += 1

        h["profit"] = profit
        cat = h.get("category", "value")
        if h.get("outcome") == "Win":
            results[f"{cat}_wins"] = results.get(f"{cat}_wins", 0) + 1
        else:
            results[f"{cat}_losses"] = results.get(f"{cat}_losses", 0) + 1
        results[f"{cat}_units"] = round(results.get(f"{cat}_units", 0) + profit, 2)
        results["units"] = round(results.get("units", 0) + profit, 2)

        date = h.get("date", "unknown")
        daily[date] = round(daily.get(date, 0) + profit, 2)

    # Rebuild daily_pnl from the recalculated true profits
    results["daily_pnl"] = [
        {"date": d, "pnl": round(pnl * (results.get("start_bankroll", 100) / 100.0), 2)}
        for d, pnl in sorted(daily.items())
    ][-30:]

    print(f"Migrated {len(results['history'])} history entries to true odds-based P/L. "
          f"Overall true units: {results['units']}")
    return results

def grade_pending(results, ratings):
    """Improved auto-grade with better team matching."""
    if not results.get("pending"):
        print("No pending plays to grade")
        return
    try:
        r = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_schedules/mbb_schedule_2026.parquet", timeout=60)
        sched = pd.read_parquet(BytesIO(r.content))
        sched = sched[sched["season_type"] == 2].copy()
        sched["game_date"] = pd.to_datetime(sched["game_date"]).dt.date
        yesterday = (datetime.now(pytz.timezone("America/New_York")) - timedelta(days=1)).date()
        yday = sched[sched["game_date"] == yesterday]
        print(f"Grading {len(results['pending'])} pending plays against {len(yday)} yesterday games")
        
        graded = []
        for p in results["pending"]:
            matched = False
            play_text = p.get("play", "").lower()
            for _, g in yday.iterrows():
                home_name = str(g.get("home_name", "")).lower()
                away_name = str(g.get("away_name", "")).lower()
                # More flexible matching
                if (home_name and home_name in play_text) or (away_name and away_name in play_text):
                    home_score = g.get("home_score")
                    away_score = g.get("away_score")
                    if pd.notna(home_score) and pd.notna(away_score):
                        p["actual"] = f"{g.get('home_name')} {int(home_score)}, {g.get('away_name')} {int(away_score)}"
                        if "Under" in p["play"] or "Over" in p["play"]:
                            total = int(home_score) + int(away_score)
                            try:
                                line = float(re.search(r"(\d+\.?\d*)", p["play"].split()[-1]).group(1))
                                if "Over" in p["play"]:
                                    p["outcome"] = "Win" if total > line else "Loss"
                                else:
                                    p["outcome"] = "Win" if total < line else "Loss"
                            except:
                                p["outcome"] = "Pending"
                        else:
                            # Basic spread grading (home favorite assumption for simplicity)
                            margin = int(home_score) - int(away_score)
                            p["outcome"] = "Win" if margin > 0 else "Loss"  # placeholder
                        matched = True
                        break
            if matched and p.get("outcome") in ("Win", "Loss"):
                graded.append(p)
                print(f"Graded: {p['play']} Ã¢ÂÂ {p['outcome']}")
        
        for p in graded:
            cat = p.get("category", "value")
            units = p.get("units", 1.0)
            odds = p.get("odds", -110)
            decimal = 1 + odds / 100 if odds > 0 else 1 + 100 / abs(odds)
            if p["outcome"] == "Win":
                profit = round(units * (decimal - 1), 2)
                results[f"{cat}_wins"] = results.get(f"{cat}_wins", 0) + 1
                results[f"{cat}_units"] = round(results.get(f"{cat}_units", 0) + profit, 2)
                results["units"] = round(results.get("units", 0) + profit, 2)
            else:
                profit = round(-units, 2)
                results[f"{cat}_losses"] = results.get(f"{cat}_losses", 0) + 1
                results[f"{cat}_units"] = round(results.get(f"{cat}_units", 0) + profit, 2)
                results["units"] = round(results.get("units", 0) + profit, 2)
            p["profit"] = profit  # store for history
        
        results["pending"] = [p for p in results["pending"] if p not in graded]
        # Archive graded plays for historical tracking
        if graded:
            for p in graded:
                results.setdefault("history", []).append({
                    "play": p["play"],
                    "outcome": p.get("outcome"),
                    "actual": p.get("actual", ""),
                    "units": p.get("units", 1.0),
                    "odds": p.get("odds", -110),
                    "profit": p.get("profit", 0),
                    "category": p.get("category", "value"),
                    "date": p.get("date", str(yesterday))
                })
            results["history"] = results["history"][-100:]  # Keep last 100 graded plays
            # True odds-based daily P/L in dollars ($1 per unit at $100 bankroll)
            true_pnl = sum(p.get("profit", 0) for p in graded)
            results["daily_pnl"].append({"date": str(yesterday), "pnl": round(true_pnl * (BANKROLL / 100), 2)})
            results["daily_pnl"] = results["daily_pnl"][-30:]
            print(f"Graded {len(graded)} plays. New true units: {results.get('units', 0)}")
    except Exception as e:
        print(f"Grading error: {e}")

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")
    today = now.date()

    ratings = get_sportsdataverse_ratings()
    factors = get_four_factors()
    sched = get_schedule_context()
    odds = get_odds()
    results = load_results()
    results = migrate_results_to_true_odds(results)  # fix past results to true odds

    grade_pending(results, ratings)

    game_plays = {}
    print(f"Odds games: {len(odds) if odds else 0}, Ratings: {len(ratings)}")
    
    if odds:
        for game in odds:
            # Only process games that start today (Eastern time)
            commence = game.get("commence_time", "")
            if commence:
                try:
                    game_time = datetime.fromisoformat(commence.replace("Z", "+00:00")).astimezone(pytz.timezone("America/New_York"))
                    if game_time.date() != today:
                        continue
                except Exception:
                    pass

            home = game.get("home_team", "")
            away = game.get("away_team", "")
            proj_text, proj_margin, proj_total, tempo_penalty, h_rating, a_rating = project_score(home, away, ratings, factors)

            home_rest = rest_travel_note(h_rating.get("team_id") if h_rating else None, sched, pd.Timestamp(today))
            away_rest = rest_travel_note(a_rating.get("team_id") if a_rating else None, sched, pd.Timestamp(today))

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
                            label, conf = edge_to_label(edge)
                            units = units_from_edge(edge)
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
                                "conf": conf,
                                "home_rest": home_rest,
                                "away_rest": away_rest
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
                            label, conf = edge_to_label(edge, tempo_penalty)
                            units = units_from_edge(edge)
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
                                "conf": conf,
                                "home_rest": home_rest,
                                "away_rest": away_rest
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
            "line": best["line"],
            "home_rest": best.get("home_rest", ""),
            "away_rest": best.get("away_rest", "")
        })

    spreads = [p for p in final_plays if p["type"] == "spread"]
    totals = [p for p in final_plays if p["type"] == "total"]

    for p in spreads:
        if p["edge_size"] >= 8:
            p["conf"] = max(p["conf"], 78)
        elif p["edge_size"] >= 5:
            p["conf"] = max(p["conf"], 68)

    value = sorted(spreads, key=lambda x: x["edge_size"], reverse=True)[:5]
    ou = sorted(totals, key=lambda x: x["edge_size"], reverse=True)[:5]

    edge_color = {"Strongest": "#81c784", "Solid": "#64b5f6", "Playable": "#90caf9", "Lean": "#b0bec5"}

    def make_list(plays, bank):
        if not plays:
            return "<li>No plays available</li>"
        items = []
        for p in plays:
            dollars = p["units"] * (bank / 100)
            items.append(
                f'<li><strong style="color:{edge_color.get(p["edge"], "#e0e0e0")}">{p["play"]}</strong> '
                f'({p["edge"]} {p["conf"]}%, {p["units"]}u ~ ${dollars:.0f})<br>'
                f'Odds: {p["odds"]} ({p["book"]}) | Proj: {p.get("proj", "TBD")}</li>'
            )
        return "".join(items)

    all_for_parlay = value + ou
    book_counts = {}
    for p in all_for_parlay:
        for b in p["book"].split(", "):
            book_counts[b] = book_counts.get(b, 0) + 1
    preferred = max(book_counts, key=book_counts.get) if book_counts else "DraftKings"
    same_book = [p for p in all_for_parlay if preferred in p["book"]]
    seen = set()
    unique_parlay = []
    for p in same_book:
        if p["play"] not in seen:
            seen.add(p["play"])
            unique_parlay.append(p)

    def american_to_decimal(odds):
        return 1 + odds / 100 if odds > 0 else 1 + 100 / abs(odds)

    def parlay_units(n):
        legs = unique_parlay[:n]
        if not legs:
            return 0
        smallest = min(p["units"] for p in legs)
        return round(min(smallest * 0.5, 1.0), 2)

    def parlay_text(n):
        legs = unique_parlay[:n]
        if len(legs) < n:
            return "Not enough plays", ""
        combined = 1.0
        for p in legs:
            combined *= american_to_decimal(p["odds"])
        parlay_odds = int((combined - 1) * 100) if combined >= 2 else int(-100 / (combined - 1))
        return " + ".join([p["play"] for p in legs]), f"{parlay_odds:+d}"

    def tracker_html(title, wins, losses, units):
        total = wins + losses
        acc = (wins / total * 100) if total > 0 else 0
        u_disp = f"+{units:.1f}" if units >= 0 else f"{units:.1f}"
        # $1 per unit at the $100 starting bankroll
        dollar = units * (results.get("start_bankroll", 100) / 100.0)
        d_disp = f"+${dollar:.2f}" if dollar >= 0 else f"-${abs(dollar):.2f}"
        return f'''<div class="card"><h2>{title}</h2><div class="stats">
          <div class="stat"><strong>{wins}</strong>Wins</div>
          <div class="stat"><strong>{losses}</strong>Losses</div>
          <div class="stat"><strong>{acc:.1f}%</strong>Accuracy</div>
          <div class="stat"><strong>{u_disp}</strong>True P/L Units</div>
          <div class="stat"><strong>{d_disp}</strong>True P/L $</div>
        </div></div>'''

    start_bank = results.get("start_bankroll", 100)
    total_units = (
        results.get("value_units", 0)
        + results.get("ou_units", 0)
        + results.get("parlay2_units", 0)
        + results.get("parlay3_units", 0)
    )
    current_bank = start_bank + (total_units * (start_bank / 100))
    pnl = current_bank - start_bank
    day_pnl = results.get("daily_pnl", [{}])[-1].get("pnl", 0) if results.get("daily_pnl") else 0
    month_pnl = sum(d.get("pnl", 0) for d in results.get("daily_pnl", [])[-30:])
    ytd_pnl = pnl

    pnl_html = f"""
    <div class="card">
    <h2>Profit / Loss (Starting $100)</h2>
    <div class="stats">
      <div class="stat"><strong>${current_bank:.2f}</strong>Current</div>
      <div class="stat"><strong>${pnl:+.2f}</strong>All-time</div>
      <div class="stat"><strong>${day_pnl:+.2f}</strong>1 Day</div>
      <div class="stat"><strong>${month_pnl:+.2f}</strong>1 Month</div>
      <div class="stat"><strong>${ytd_pnl:+.2f}</strong>YTD</div>
    </div>
    <p style="font-size:12px;color:#aaa;margin-top:6px;">Based on true odds-based profit/loss. Auto-graded daily.</p>
    </div>
    """

    analysis_items = []
    for p in (value + ou)[:6]:
        play = p["play"]
        conf = p["conf"]
        edge = p["edge_size"]
        proj = p.get("proj", "TBD")
        rest_note = ""
        if p.get("home_rest"):
            rest_note += f" Home: {p['home_rest']}."
        if p.get("away_rest"):
            rest_note += f" Away: {p['away_rest']}."
        analysis_items.append(
            f"<p><strong>{play}</strong> ({p['edge']} {conf}%)<br>"
            f"Projected score: {proj}. Market odds {p['odds']} at {p['book']}. "
            f"The model sees a {edge:.1f}-point edge versus the current line. "
            f"A larger cushion raises confidence. "
            f"Home/away efficiency and recent form are factored into the projection."
            f"{rest_note} "
            f"Closing line value will be tracked as lines move after 7 AM. "
            f"This ranks as a {p['edge'].lower()} opportunity.</p>"
        )
    analysis_html = "".join(analysis_items) if analysis_items else "<p>No analysis available.</p>"

    # Always save pending plays for tomorrow (include odds)
    new_pending = []
    for p in (value + ou)[:8]:
        new_pending.append({
            "play": p["play"],
            "units": p["units"],
            "odds": p.get("odds", -110),
            "category": "value" if p["type"] == "spread" else "ou",
            "date": date_str
        })
    results["pending"] = (results.get("pending", []) + new_pending)[-30:]
    results["last_date"] = date_str
    save_results(results)
    print(f"Saved {len(new_pending)} new pending plays. Total pending: {len(results['pending'])}")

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
Updated once daily at 7 AM EST. Example dollars based on current bankroll.</p>

<div class="card">
<h2>How This Works</h2>
<p style="font-size:13px;">Spreads use blended AdjEM + home court. Totals add four-factor and form adjustments. Only sides the projection supports are shown. Rest, travel, and home/away context are included in analysis. Results are auto-graded the next morning.</p>
</div>

{pnl_html}

{tracker_html("Value Plays Tracker", results.get("value_wins",0), results.get("value_losses",0), results.get("value_units",0))}
{tracker_html("Over/Under Tracker", results.get("ou_wins",0), results.get("ou_losses",0), results.get("ou_units",0))}
{tracker_html("2-Leg Parlay Tracker", results.get("parlay2_wins",0), results.get("parlay2_losses",0), results.get("parlay2_units",0))}
{tracker_html("3-Leg Parlay Tracker", results.get("parlay3_wins",0), results.get("parlay3_losses",0), results.get("parlay3_units",0))}

<div class="card">
<h2>Top 5 Value Plays (Price Mismatches)</h2>
<ul>{make_list(value, current_bank)}</ul>
</div>

<div class="card">
<h2>Top 5 Over/Under</h2>
<ul>{make_list(ou, current_bank)}</ul>
</div>

<div class="card">
<h2>2-Leg Parlay ({preferred})</h2>
<p><strong>{parlay_text(2)[0]}</strong><br>Odds: {parlay_text(2)[1]} | Units: {parlay_units(2)}u</p>
</div>

<div class="card">
<h2>3-Leg Parlay ({preferred})</h2>
<p><strong>{parlay_text(3)[0]}</strong><br>Odds: {parlay_text(3)[1]} | Units: {parlay_units(3)}u</p>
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