import json
import os
import re
from datetime import datetime, timedelta
from io import BytesIO
import requests
import pytz
import pandas as pd
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.preprocessing import StandardScaler
import pickle

BANKROLL = 100

def normalize_name(name):
    if not name or not isinstance(name, str):
        return ""
    name = name.lower().strip()
    replacements = {
        "uconn": "connecticut", "ucla": "ucla", "usc": "southern california",
        "lsu": "louisiana state", "ole miss": "mississippi", "pitt": "pittsburgh",
        "smu": "southern methodist", "tcu": "texas christian", "unc": "north carolina",
        "ucf": "central florida", "unlv": "nevada las vegas", "utep": "texas el paso",
        "vcu": "virginia commonwealth", "byu": "brigham young",
        "umass": "massachusetts", "uab": "alabama birmingham",
        "utsa": "texas san antonio", "utrgv": "texas rio grande valley",
        "niu": "northern illinois", "siu": "southern illinois",
        "emu": "eastern michigan", "wmu": "western michigan",
        "cmu": "central michigan", "bgsu": "bowling green",
        "ohio st": "ohio state", "michigan st": "michigan state",
        "penn st": "penn state", "florida st": "florida state",
        "nc state": "north carolina state", "miami fl": "miami",
        "miami oh": "miami ohio", "texas a&m": "texas am",
        "saint josephs": "st josephs", "saint marys": "st marys",
        "saint louis": "st louis", "loyola chicago": "loyola",
        "loyola marymount": "loyola marymount", "cal baptist": "california baptist",
        "long beach st": "long beach state", "san diego st": "san diego state",
        "fresno st": "fresno state", "boise st": "boise state",
        "arizona st": "arizona state", "oregon st": "oregon state",
        "washington st": "washington state", "colorado st": "colorado state",
        "iowa st": "iowa state", "kansas st": "kansas state",
        "oklahoma st": "oklahoma state", "texas tech": "texas tech"
    }
    for short, full in replacements.items():
        if short in name:
            name = name.replace(short, full)
    return re.sub(r'[^a-z0-9 ]', '', name)

def get_odds():
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        print("No ODDS_API_KEY")
        return []
    url = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds"
    params = {
        "apiKey": key,
        "regions": "us",
        "markets": "spreads,totals",
        "oddsFormat": "american",
        "bookmakers": "draftkings,fanduel"
    }
    try:
        r = requests.get(url, params=params, timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"Odds error: {e}")
        return []

def get_sportsdataverse_ratings():
    ratings = {}
    try:
        url = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_team_boxscores/mbb_team_box_2026.parquet"
        r = requests.get(url, timeout=60)
        df = pd.read_parquet(BytesIO(r.content))
        df = df[df["season_type"] == 2].copy()
        if df.empty:
            return ratings
        for team_id, group in df.groupby("team_id"):
            if len(group) < 5:
                continue
            team_name = group["team_display_name"].iloc[0]
            off_rating = group["team_score"].mean()
            def_rating = group["opponent_team_score"].mean()
            adj_em = off_rating - def_rating
            tempo = group["pace"].mean() if "pace" in group.columns else 68.0
            games = len(group)
            ratings[team_name] = {
                "team_id": team_id,
                "adj_em": adj_em,
                "tempo": tempo,
                "games": games,
                "off_rating": off_rating,
                "def_rating": def_rating
            }
            ratings[normalize_name(team_name)] = ratings[team_name]
        print(f"Loaded ratings for {len(ratings)//2} teams")
    except Exception as e:
        print(f"Ratings error: {e}")
    return ratings

def get_four_factors():
    factors = {}
    try:
        url = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_team_boxscores/mbb_team_box_2026.parquet"
        r = requests.get(url, timeout=60)
        df = pd.read_parquet(BytesIO(r.content))
        df = df[df["season_type"] == 2].copy()
        for team, group in df.groupby("team_display_name"):
            if len(group) < 5:
                continue
            efg = group.get("field_goals_made", 0).sum() + 0.5 * group.get("three_point_field_goals_made", 0).sum()
            fga = group.get("field_goals_attempted", 1).sum()
            efg_pct = efg / fga if fga > 0 else 0.5
            tov = group.get("turnovers", 0).sum()
            fta = group.get("free_throws_attempted", 0).sum()
            tov_pct = tov / (fga + 0.44 * fta + tov) if (fga + fta + tov) > 0 else 0.18
            orb = group.get("offensive_rebounds", 0).sum()
            opp_drb = group.get("opponent_defensive_rebounds", 1).sum()
            orb_pct = orb / (orb + opp_drb) if (orb + opp_drb) > 0 else 0.3
            factors[team] = {"eFG": efg_pct, "TOV": tov_pct, "ORB": orb_pct}
            factors[normalize_name(team)] = factors[team]
    except Exception as e:
        print(f"Four factors error: {e}")
    return factors

def load_training_data():
    if os.path.exists("training_data.json"):
        with open("training_data.json") as f:
            return json.load(f)
    return {"spreads": [], "totals": []}

def save_training_data(data):
    with open("training_data.json", "w") as f:
        json.dump(data, f, indent=2)

def project_score(home, away, ratings, factors=None):
    h = find_team(home, ratings)
    a = find_team(away, ratings)
    if not h or not a:
        return "TBD", None, None, 0, None, None
    em_diff = h.get("adj_em", 0) - a.get("adj_em", 0)
    hca = 3.5
    margin = (em_diff * 0.7) + hca
    tempo = (h.get("tempo", 68) + a.get("tempo", 68)) / 2
    total = 140 + (em_diff * 0.3)
    return f"{home} {(total + margin)/2:.0f}, {away} {(total - margin)/2:.0f}", margin, total, 0, h, a

def build_features(home, away, ratings, factors, spread_line=None, total_line=None):
    h = find_team(home, ratings)
    a = find_team(away, ratings)
    if not h or not a:
        return None
    hf = factors.get(home) or factors.get(normalize_name(home)) or {}
    af = factors.get(away) or factors.get(normalize_name(away)) or {}
    
    em_diff = h.get("adj_em", 0) - a.get("adj_em", 0)
    tempo_diff = h.get("tempo", 68) - a.get("tempo", 68)
    efg_diff = hf.get("eFG", 0.5) - af.get("eFG", 0.5)
    tov_diff = af.get("TOV", 0.18) - hf.get("TOV", 0.18)
    orb_diff = hf.get("ORB", 0.3) - af.get("ORB", 0.3)
    
    features = [
        em_diff,
        tempo_diff,
        efg_diff,
        tov_diff,
        orb_diff,
        h.get("games", 10) / 30,
        a.get("games", 10) / 30
    ]
    return features

def train_models(training):
    models = {"spread": {}, "total": {}}
    scalers = {"spread": None, "total": None}
    
    # Spread models
    if len(training["spreads"]) >= 20:
        X = np.array([d["features"] for d in training["spreads"]])
        y = np.array([d["cover"] for d in training["spreads"]])
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        scalers["spread"] = scaler
        
        # Logistic Regression
        lr = LogisticRegression(max_iter=1000)
        lr.fit(X_scaled, y)
        models["spread"]["logistic"] = lr
        
        # Gradient Boosting
        gb = GradientBoostingClassifier(n_estimators=50, max_depth=3, random_state=42)
        gb.fit(X_scaled, y)
        models["spread"]["gradient_boost"] = gb
        
        print(f"Trained spread models on {len(y)} samples")
    
    # Total models
    if len(training["totals"]) >= 20:
        X = np.array([d["features"] for d in training["totals"]])
        y = np.array([d["over"] for d in training["totals"]])
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        scalers["total"] = scaler
        
        lr = LogisticRegression(max_iter=1000)
        lr.fit(X_scaled, y)
        models["total"]["logistic"] = lr
        
        gb = GradientBoostingClassifier(n_estimators=50, max_depth=3, random_state=42)
        gb.fit(X_scaled, y)
        models["total"]["gradient_boost"] = gb
        
        print(f"Trained total models on {len(y)} samples")
    
    return models, scalers

def select_best_model(models, recent_results, model_type):
    """Select the model with best recent performance. For now returns logistic as default."""
    if not models.get(model_type):
        return None, "none"
    # Simple selection: prefer logistic until we have performance tracking
    if "logistic" in models[model_type]:
        return models[model_type]["logistic"], "logistic"
    return list(models[model_type].values())[0], list(models[model_type].keys())[0]

def predict_prob(features, model, scaler):
    if model is None or scaler is None or features is None:
        return 0.5
    X = scaler.transform([features])
    return model.predict_proba(X)[0][1]

def find_team(name, ratings):
    if not name or not ratings:
        return None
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

def load_results():
    if os.path.exists("results.json"):
        with open("results.json") as f:
            return json.load(f)
    return {
        "value_wins": 0, "value_losses": 0, "value_units": 0.0,
        "ou_wins": 0, "ou_losses": 0, "ou_units": 0.0,
        "parlay2_wins": 0, "parlay2_losses": 0, "parlay2_units": 0.0,
        "parlay3_wins": 0, "parlay3_losses": 0, "parlay3_units": 0.0,
        "units": 0.0, "history": [], "daily_pnl": [], "pending": [],
        "start_bankroll": 100
    }

def save_results(results):
    with open("results.json", "w") as f:
        json.dump(results, f, indent=2)

def grade_pending(results, ratings, factors, training):
    """Grade pending plays and add them to training data."""
    if not results.get("pending"):
        return
    try:
        r = requests.get("https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_schedules/mbb_schedule_2026.parquet", timeout=60)
        sched = pd.read_parquet(BytesIO(r.content))
        sched = sched[sched["season_type"] == 2].copy()
        sched["game_date"] = pd.to_datetime(sched["game_date"]).dt.date
        yesterday = (datetime.now(pytz.timezone("America/New_York")) - timedelta(days=1)).date()
        yday = sched[sched["game_date"] == yesterday]
        
        graded = []
        for p in results["pending"]:
            play_text = p.get("play", "").lower()
            for _, g in yday.iterrows():
                home_name = str(g.get("home_name", "")).lower()
                away_name = str(g.get("away_name", "")).lower()
                if (home_name and home_name in play_text) or (away_name and away_name in play_text):
                    home_score = g.get("home_score")
                    away_score = g.get("away_score")
                    if pd.notna(home_score) and pd.notna(away_score):
                        actual = f"{g.get('home_name')} {int(home_score)}, {g.get('away_name')} {int(away_score)}"
                        features = build_features(g.get("home_name"), g.get("away_name"), ratings, factors)
                        if features is None:
                            continue
                        if "Under" in p["play"] or "Over" in p["play"]:
                            total = int(home_score) + int(away_score)
                            try:
                                line = float(re.search(r"(\d+\.?\d*)", p["play"].split()[-1]).group(1))
                                over = total > line
                                training["totals"].append({"features": features, "over": 1 if over else 0})
                                p["outcome"] = "Win" if (("Over" in p["play"] and over) or ("Under" in p["play"] and not over)) else "Loss"
                            except:
                                p["outcome"] = "Pending"
                        else:
                            # Spread
                            margin = int(home_score) - int(away_score)
                            try:
                                line = float(re.search(r"([+-]?\d+\.?\d*)", p["play"]).group(1))
                                covered = margin > -line if "home" in p["play"].lower() else margin < line
                                training["spreads"].append({"features": features, "cover": 1 if covered else 0})
                                p["outcome"] = "Win" if covered else "Loss"
                            except:
                                p["outcome"] = "Pending"
                        p["actual"] = actual
                        graded.append(p)
                        break
        
        # Update results counters with true P/L
        for p in graded:
            cat = p.get("category", "value")
            units = p.get("units", 1.0)
            odds = p.get("odds", -110)
            decimal = 1 + odds / 100 if odds > 0 else 1 + 100 / abs(odds)
            if p["outcome"] == "Win":
                profit = units * (decimal - 1)
                results[f"{cat}_wins"] = results.get(f"{cat}_wins", 0) + 1
                results[f"{cat}_units"] = results.get(f"{cat}_units", 0) + profit
                results["units"] = results.get("units", 0) + profit
            else:
                results[f"{cat}_losses"] = results.get(f"{cat}_losses", 0) + 1
                results[f"{cat}_units"] = results.get(f"{cat}_units", 0) - units
                results["units"] = results.get("units", 0) - units
            results.setdefault("history", []).append(p)
        
        results["pending"] = [p for p in results["pending"] if p not in graded]
        print(f"Graded {len(graded)} plays. Training samples: spreads={len(training['spreads'])}, totals={len(training['totals'])}")
    except Exception as e:
        print(f"Grading error: {e}")

def main():
    now = datetime.now(pytz.timezone("America/New_York"))
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%I:%M %p EST")
    today = now.date()

    ratings = get_sportsdataverse_ratings()
    factors = get_four_factors()
    odds = get_odds()
    results = load_results()
    training = load_training_data()
    grade_pending(results, ratings, factors, training)
    models, scalers = train_models(training)

    detected_games = 0
    game_plays = {}

    print(f"Odds games: {len(odds) if odds else 0}")

    use_ml = len(training["spreads"]) >= 20 and models.get("spread")
    spread_model, spread_model_name = select_best_model(models, [], "spread")
    total_model, total_model_name = select_best_model(models, [], "total")
    print(f"Using ML: {use_ml} | Spread model: {spread_model_name} | Total model: {total_model_name}")

    if odds:
        for game in odds:
            commence = game.get("commence_time", "")
            if commence:
                try:
                    game_time = datetime.fromisoformat(commence.replace("Z", "+00:00")).astimezone(pytz.timezone("America/New_York"))
                    if game_time.date() != today:
                        continue
                except:
                    pass

            detected_games += 1
            home = game.get("home_team", "")
            away = game.get("away_team", "")
            features = build_features(home, away, ratings, factors)
            proj_text, proj_margin, proj_total, _, _, _ = project_score(home, away, ratings, factors)

            for book in game.get("bookmakers", []):
                book_name = "DraftKings" if "draftkings" in book.get("key", "") else "FanDuel"
                for market in book.get("markets", []):
                    if market["key"] == "spreads":
                        for o in market["outcomes"]:
                            team = o["name"]
                            line = o.get("point", 0)
                            if use_ml and spread_model is not None:
                                prob = predict_prob(features, spread_model, scalers["spread"])
                                prob = predict_prob(features, models["spread"], scalers["spread"])
                                implied = abs(o.get("price", -110)) / (abs(o.get("price", -110)) + 100) if o.get("price", -110) < 0 else 100 / (o.get("price", -110) + 100)
                                edge = prob - implied
                                if edge > 0.05:
                                    game_plays.setdefault(f"{team}|spread", []).append({
                                        "play": f"{team} {line:+.1f}",
                                        "odds": o.get("price", -110),
                                        "book": book_name,
                                        "edge": edge * 100,
                                        "prob": prob,
                                        "proj": proj_text,
                                        "type": "spread",
                                        "units": min(5.0, max(0.5, edge * 40))
                                    })
                            else:
                                # Rule-based fallback
                                if team == home:
                                    if proj_margin is None or proj_margin <= -line:
                                        continue
                                    edge = proj_margin + line
                                else:
                                    if proj_margin is None or proj_margin >= line:
                                        continue
                                    edge = line - proj_margin
                                if edge >= 5:
                                    game_plays.setdefault(f"{team}|spread", []).append({
                                        "play": f"{team} {line:+.1f}",
                                        "odds": o.get("price", -110),
                                        "book": book_name,
                                        "edge": edge,
                                        "prob": 0.55 + edge/100,
                                        "proj": proj_text,
                                        "type": "spread",
                                        "units": min(5.0, max(0.5, edge / 3))
                                    })
                    if market["key"] == "totals":
                        for o in market["outcomes"]:
                            if o["name"] not in ("Over", "Under"):
                                continue
                            line = o.get("point", 0)
                            side = o["name"]
                            if use_ml and total_model is not None:
                                prob = predict_prob(features, models["total"], scalers["total"])
                                if side == "Under":
                                    prob = 1 - prob
                                implied = abs(o.get("price", -110)) / (abs(o.get("price", -110)) + 100) if o.get("price", -110) < 0 else 100 / (o.get("price", -110) + 100)
                                edge = prob - implied
                                if edge > 0.05:
                                    game_plays.setdefault(f"{away} vs {home}|total|{side}", []).append({
                                        "play": f"{away} vs {home} {side} {line}",
                                        "odds": o.get("price", -110),
                                        "book": book_name,
                                        "edge": edge * 100,
                                        "prob": prob,
                                        "proj": proj_text,
                                        "type": "total",
                                        "units": min(5.0, max(0.5, edge * 40))
                                    })
                            else:
                                # Rule-based fallback
                                if proj_total is None:
                                    continue
                                if side == "Over" and proj_total <= line:
                                    continue
                                if side == "Under" and proj_total >= line:
                                    continue
                                edge = abs(proj_total - line)
                                if edge >= 5:
                                    game_plays.setdefault(f"{away} vs {home}|total|{side}", []).append({
                                        "play": f"{away} vs {home} {side} {line}",
                                        "odds": o.get("price", -110),
                                        "book": book_name,
                                        "edge": edge,
                                        "prob": 0.55 + edge/100,
                                        "proj": proj_text,
                                        "type": "total",
                                        "units": min(5.0, max(0.5, edge / 3))
                                    })

    final_plays = []
    for key, entries in game_plays.items():
        if entries:
            best = max(entries, key=lambda e: e["edge"])
            final_plays.append(best)

    value = sorted([p for p in final_plays if p["type"] == "spread"], key=lambda x: x["edge"], reverse=True)[:5]
    ou = sorted([p for p in final_plays if p["type"] == "total"], key=lambda x: x["edge"], reverse=True)[:5]

    def make_list(plays, detected):
        if not plays:
            if detected > 0:
                return "<li>Games detected but no plays met the model threshold</li>"
            return "<li>No games scheduled today</li>"
        items = []
        for p in plays:
            proj = p.get("proj", "")
            explanation = ""
            if p["type"] == "spread":
                explanation = f"The model projects a margin that differs from the line by {p['edge']:.1f} points, suggesting value on this side."
            else:
                explanation = f"The model projects a total that differs from the line by {p['edge']:.1f} points, favoring the {p['play'].split()[-2].lower()}."
            items.append(
                f'<li><strong>{p["play"]}</strong> (Edge {p["edge"]:.1f} pts, {p["units"]:.1f}u)<br>'
                f'<small>Odds: {p["odds"]} ({p["book"]}) | Proj: {proj}</small><br>'
                f'<small class="subtitle">{explanation}</small></li>'
            )
        return "".join(items)

    # Save pending
    new_pending = []
    for p in (value + ou)[:8]:
        new_pending.append({
            "play": p["play"],
            "units": p["units"],
            "odds": p["odds"],
            "proj": p.get("proj", ""),
            "category": "value" if p["type"] == "spread" else "ou",
            "date": date_str
        })
    results["pending"] = new_pending

    start_bank = results.get("start_bankroll", 100)
    total_units = results.get("units", 0)
    current_bank = start_bank + (total_units * (start_bank / 100))

    def tracker_html(title, wins, losses, units):
        total = wins + losses
        acc = (wins / total * 100) if total > 0 else 0
        u_disp = f"+{units:.1f}" if units >= 0 else f"{units:.1f}"
        return f'''<div class="card"><h2>{title}</h2><div class="stats">
          <div class="stat"><strong>{wins}</strong>Wins</div>
          <div class="stat"><strong>{losses}</strong>Losses</div>
          <div class="stat"><strong>{acc:.1f}%</strong>Accuracy</div>
          <div class="stat"><strong>{u_disp}</strong>True P/L Units</div>
        </div></div>'''

    start_bank = results.get("start_bankroll", 100)
    total_units = results.get("units", 0)
    current_bank = start_bank + (total_units * (start_bank / 100))
    pnl = current_bank - start_bank

    # Previous day results
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    prev_results = [h for h in results.get("history", []) if h.get("date") == yesterday]
    prev_html = ""
    if prev_results:
        prev_items = []
        for r in prev_results:
            outcome_class = "positive" if r.get("outcome") == "Win" else "negative"
            prev_items.append(f'<li><strong>{r.get("play")}</strong> â <span class="{outcome_class}">{r.get("outcome")}</span><br><small>Actual: {r.get("actual", "")}</small><br><small>Proj: {r.get("proj", "N/A")}</small></li>')
        prev_html = f'<div class="card"><h2>Yesterday\'s Results</h2><ul>{"".join(prev_items)}</ul></div>'
    else:
        prev_html = '<div class="card"><h2>Yesterday\'s Results</h2><p class="subtitle">No graded plays from yesterday.</p></div>'

    html = f'''<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>NCAAB Edges</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0f0f0f; color: #e8e8e8; margin: 0; padding: 12px; line-height: 1.45; }}
.card {{ background: #1a1a1a; border-radius: 14px; padding: 18px; margin-bottom: 14px; box-shadow: 0 2px 8px rgba(0,0,0,0.3); }}
h1 {{ margin: 0 0 8px 0; font-size: 1.6em; color: #64b5f6; }}
h2 {{ margin: 0 0 12px 0; font-size: 1.25em; color: #90caf9; }}
ul {{ padding-left: 18px; margin: 6px 0; }}
li {{ margin-bottom: 10px; }}
.stats {{ display: flex; justify-content: space-around; text-align: center; margin-top: 8px; }}
.stat {{ flex: 1; }}
.stat strong {{ display: block; font-size: 1.4em; font-weight: 600; }}
.positive {{ color: #66bb6a; }}
.negative {{ color: #ef5350; }}
.bankroll {{ font-size: 1.1em; }}
.subtitle {{ color: #aaa; font-size: 0.9em; }}
</style></head>
<body>
<div class="card">
  <h1>NCAAB Edges</h1>
  <p class="subtitle">Daily college basketball betting edges using efficiency metrics and a machine learning model that improves as results are graded.</p>
  <p class="subtitle">Started: December 23, 2025 &nbsp;|&nbsp; Initial bankroll: $100</p>
  <p class="bankroll" style="margin-top:12px;">Bankroll: <strong>${current_bank:.2f}</strong></p>
  <p>Units: <strong>{total_units:+.1f}</strong> &nbsp;|&nbsp; P/L: <span class="{"positive" if pnl >= 0 else "negative"}">{pnl:+.2f}</span></p>
  <p class="subtitle">Updated {date_str} {time_str}</p>
</div>

<div class="card"><h2>Top Value Plays <span class="subtitle">({'ML Model' if use_ml else 'Rule-Based'})</span></h2>
<ul>{make_list(value, detected_games)}</ul></div>

<div class="card"><h2>Top Over/Under <span class="subtitle">({'ML Model' if use_ml else 'Rule-Based'})</span></h2>
<ul>{make_list(ou, detected_games)}</ul></div>

{prev_html}

{tracker_html("Value Plays", results.get("value_wins", 0), results.get("value_losses", 0), results.get("value_units", 0))}
{tracker_html("Over/Under", results.get("ou_wins", 0), results.get("ou_losses", 0), results.get("ou_units", 0))}
{tracker_html("2-Leg Parlay", results.get("parlay2_wins", 0), results.get("parlay2_losses", 0), results.get("parlay2_units", 0))}
{tracker_html("3-Leg Parlay", results.get("parlay3_wins", 0), results.get("parlay3_losses", 0), results.get("parlay3_units", 0))}

<div class="card"><h2>Model Updates</h2>
<p class="subtitle">Spread model: <strong>{spread_model_name}</strong> | Total model: <strong>{total_model_name}</strong></p>
<p class="subtitle">Training samples - Spreads: {len(training.get('spreads', []))} | Totals: {len(training.get('totals', []))}</p>
<p class="subtitle">Currently using {'ML models' if use_ml else 'rule-based logic'}.</p>
</div>
</body></html>'''

    with open("index.html", "w") as f:
        f.write(html)
    save_results(results)
    save_training_data(training)
    print(f"Generated page. Detected games: {detected_games}, Plays: {len(value)+len(ou)}")

if __name__ == "__main__":
    main()