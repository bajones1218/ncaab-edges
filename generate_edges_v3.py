"""NCAAB Edges v3: paper-only dashboard. pip install requests pandas pyarrow"""
import os, json, re, html, math, hashlib, time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from io import BytesIO
from collections import defaultdict
import requests
import pandas as pd

ROOT = Path(__file__).resolve().parent
ET = ZoneInfo('America/New_York')
NOW = datetime.now(ET)
SEASON = os.getenv('NCAAB_SEASON', str(NOW.year + (NOW.month >= 7)))
BOX = f'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_team_boxscores/team_box_{SEASON}.parquet'
SCHEDULE = f'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_schedules/mbb_schedule_{SEASON}.parquet'

ALIASES = {
    'uconn': 'connecticut',
    'unc': 'north carolina',
    'usc': 'southern california',
    'lsu': 'louisiana state',
    'ole miss': 'mississippi',
    'pitt': 'pittsburgh',
    'byu': 'brigham young',
    'nc state': 'north carolina state',
    'utrgv': 'ut rio grande valley',
    'ut rio grande valley': 'ut rio grande valley',
    'uic': 'illinois chicago',
    'illinois chicago': 'illinois chicago',
    'penn': 'pennsylvania',
    'pennsylvania': 'penn',
    'saint marys': 'saint marys',
    'st marys': 'saint marys',
    'prairie view panthers': 'prairie view am panthers',
    'new orleans': 'new orleans',
    'omaha': 'omaha',
}

HEADERS = {'User-Agent': 'ncaab-paper-tracker/3.0'}
CUTOFF = datetime(2026, 12, 29).date()

def norm(s):
    if not s:
        return ''
    s = re.sub(r'&', ' and ', str(s).lower())
    s = re.sub(r'[^a-z0-9 ]', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    s = re.sub(r'\bst\b', 'state', s)
    s = re.sub(r'\bst\.', 'state', s)
    s = re.sub(r'\buniv\b', 'university', s)
    s = re.sub(r'\ba and m\b', 'am', s)
    return ALIASES.get(s, s)

def etday(s):
    try:
        return pd.to_datetime(s, utc=True).tz_convert(ET).date()
    except Exception:
        return None

def fetch(url):
    urls = [url]
    if 'team_box_' in url:
        urls.append(f'https://raw.githubusercontent.com/sportsdataverse/hoopR-mbb-data/main/mbb/team_box/parquet/team_box_{SEASON}.parquet')
    error = None
    for u in urls:
        try:
            r = requests.get(u, timeout=55, headers=HEADERS)
            r.raise_for_status()
            return pd.read_parquet(BytesIO(r.content))
        except Exception as e:
            error = e
    raise RuntimeError(str(error))

def load(name, default):
    p = ROOT / name
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding='utf-8'))

def save(name, obj):
    p = ROOT / name
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    tmp.replace(p)

def num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None

def dec_odds(o):
    return 1 + 100 / abs(o) if o < 0 else 1 + o / 100

def profit(status, stake, odds):
    return round(stake * (dec_odds(odds) - 1) if status == 'win' else -stake if status == 'loss' else 0, 4)

def result(p, home, away):
    if p['market'] == 'totals':
        diff = (home + away - float(p['line'])) * (1 if p['side'] == 'Over' else -1)
    else:
        diff = (home - away if norm(p['side']) == norm(p['home']) else away - home) + float(p['line'])
    return 'win' if diff > 0 else 'loss' if diff < 0 else 'push'

def keygame(day, home, away):
    return '|'.join([str(day), norm(home), norm(away)])

def keypick(day, home, away, market, side, line):
    return '|'.join([keygame(day, home, away), market, norm(side), str(float(line))])

def games_from_schedule(df):
    required = {'date', 'home_name', 'away_name', 'home_score', 'away_score'}
    if not required.issubset(df.columns):
        raise ValueError('Schedule missing: ' + str(required - set(df.columns)))
    out = {}
    for g in df.to_dict('records'):
        day = etday(g['date'])
        if day is None:
            continue
        k = keygame(day, g['home_name'], g['away_name'])
        out.setdefault(k, []).append(g)
    return out

def historical_games(df, cutoff):
    out = {}
    for g in df.to_dict('records'):
        day = etday(g.get('date'))
        if day is None or day >= cutoff:
            continue
        h = num(g.get('home_score'))
        a = num(g.get('away_score'))
        if h is None or a is None:
            continue
        k = keygame(day, g['home_name'], g['away_name'])
        if k in out:
            continue
        out[k] = {
            'key': k, 'date': str(day), 'home': str(g['home_name']), 'away': str(g['away_name']),
            'home_score': h, 'away_score': a, 'total': h + a, 'margin': h - a
        }
    return out

def box_rows(df, cutoff):
    needed = {'game_date', 'team_display_name', 'team_score', 'opponent_team_score', 'season_type'}
    if not needed.issubset(df.columns):
        raise ValueError('Boxscore missing: ' + str(needed - set(df.columns)))
    d = df.copy()
    d['day'] = pd.to_datetime(d.game_date, utc=True, errors='coerce').dt.tz_convert(ET).dt.date
    d = d[(d.day < cutoff) & (pd.to_numeric(d.season_type, errors='coerce') == 2)]
    d['scored'] = pd.to_numeric(d.team_score, errors='coerce')
    d['allowed'] = pd.to_numeric(d.opponent_team_score, errors='coerce')
    d = d.dropna(subset=['day', 'scored', 'allowed']).sort_values('day')
    return [(row.day, norm(row.team_display_name), float(row.scored), float(row.allowed)) for row in d.itertuples()]

def ratings(rows, cutoff):
    teams = defaultdict(list)
    for day, name, scored, allowed in rows:
        if day < cutoff:
            teams[name].append((scored, allowed))
    return {
        k: (sum(x for x, y in v) / len(v), sum(y for x, y in v) / len(v), len(v))
        for k, v in teams.items() if len(v) >= 5
    }

def project(h, a):
    hp = (h[0] + a[1]) / 2 + 1.5
    ap = (a[0] + h[1]) / 2 - 1.5
    return hp, ap

def historical_predictions(games, rows, existing):
    seen = set(existing)
    days = sorted({x['date'] for x in games.values() if x['key'] not in seen})
    added = []
    for ds in days:
        day = datetime.fromisoformat(ds).date()
        r = ratings(rows, day)
        for g in games.values():
            if g['date'] != ds or g['key'] in seen:
                continue
            h = r.get(norm(g['home']))
            a = r.get(norm(g['away']))
            item = dict(g, model_version='v3-baseline')
            if h and a:
                hp, ap = project(h, a)
                item.update(
                    pred_home=round(hp, 2), pred_away=round(ap, 2),
                    pred_total=round(hp + ap, 2), pred_margin=round(hp - ap, 2),
                    total_error=round(hp + ap - g['total'], 2),
                    margin_error=round(hp - ap - g['margin'], 2)
                )
            else:
                item['prediction_status'] = 'insufficient_pre_game_history'
            added.append(item)
            seen.add(g['key'])
    return added

def model_accuracy(history):
    games = [g for g in history if 'pred_margin' in g and 'pred_total' in g and g.get('margin') is not None]
    if not games:
        return None
    games.sort(key=lambda x: x.get('date', ''))
    spread_correct = 0
    spread_n = 0
    for g in games:
        m = g['margin']
        pm = g['pred_margin']
        if m != 0:
            spread_n += 1
            if (pm > 0 and m > 0) or (pm < 0 and m < 0):
                spread_correct += 1
    spread_acc = spread_correct / spread_n if spread_n else None
    total_mae = sum(abs(g['pred_total'] - g['total']) for g in games) / len(games)
    within_8 = sum(1 for g in games if abs(g['pred_total'] - g['total']) <= 8) / len(games)
    window = 50
    rolling = []
    for i in range(len(games)):
        if i >= window - 1:
            recent = games[i - window + 1:i + 1]
            rc = sum(1 for x in recent if x['margin'] != 0 and ((x['pred_margin'] > 0 and x['margin'] > 0) or (x['pred_margin'] < 0 and x['margin'] < 0)))
            rn = sum(1 for x in recent if x['margin'] != 0)
            rolling.append(rc / rn if rn else 0)
    return {
        'n': len(games),
        'spread_acc': spread_acc,
        'spread_n': spread_n,
        'total_mae': total_mae,
        'total_within_8': within_8,
        'rolling': rolling
    }

def grade_pending(ledger, results):
    for p in ledger:
        if p.get('status') != 'pending':
            continue
        day = etday(p.get('time'))
        matches = results.get(keygame(day, p.get('home'), p.get('away')), [])
        if len(matches) != 1:
            p['grade_note'] = 'Awaiting unique completed schedule match' if not matches else 'Ambiguous schedule match'
            continue
        g = matches[0]
        h = num(g.get('home_score'))
        a = num(g.get('away_score'))
        if h is None or a is None:
            p['grade_note'] = 'Final score not yet available'
            continue
        p['final_home'] = h
        p['final_away'] = a
        p['status'] = result(p, h, a)
        p['profit'] = profit(p['status'], float(p['stake']), float(p['odds']))
        p['graded_at'] = NOW.isoformat()
        p.pop('grade_note', None)

def confidence(gap, market, games):
    minimum = 5 if market == 'spreads' else 8
    extra = gap - minimum
    if games < 5 or extra < 0:
        return 'Low', 0.0
    if extra < 1.5:
        return 'Moderate', 0.25
    if extra < 3.5:
        return 'Strong', 0.5
    if extra < 6:
        return 'Very strong', 0.75
    return 'Exceptional', 1.0

def eligible_picks(api_games, r, target_day):
    best = {}
    allgames = []
    now_utc = pd.Timestamp.now(tz='UTC')
    for game in api_games:
        game_day = etday(game.get('commence_time'))
        if game_day != target_day:
            continue
        if pd.to_datetime(game.get('commence_time'), utc=True) <= now_utc:
            continue
        home, away = game['home_team'], game['away_team']
        h = r.get(norm(home))
        a = r.get(norm(away))
        hp, ap = project(h, a) if h and a else (None, None)
        slate = {
            'home': home,
            'away': away,
            'time': game['commence_time'],
            'projection': None,
            'pred_margin': None,
            'pred_total': None,
            'fd_spread': None,
            'fd_total': None,
            'lines': []
        }
        if hp is not None:
            slate['projection'] = f'{away} {ap:.1f}, {home} {hp:.1f}'
            slate['pred_margin'] = round(hp - ap, 1)
            slate['pred_total'] = round(hp + ap, 1)
        for book in game.get('bookmakers', []):
            if book.get('key') != 'fanduel':
                continue
            for market in book.get('markets', []):
                kind = market.get('key')
                if kind not in ('spreads', 'totals'):
                    continue
                for o in market.get('outcomes', []):
                    side = o.get('name')
                    line = num(o.get('point'))
                    odds = num(o.get('price'))
                    if line is None or odds is None or odds == 0:
                        continue
                    slate['lines'].append(f'{side} {line:+g} ({odds:+g})')
                    if kind == 'spreads' and norm(side) == norm(home):
                        slate['fd_spread'] = line
                    elif kind == 'totals' and side == 'Over':
                        slate['fd_total'] = line
                    if hp is None:
                        continue
                    if kind == 'spreads':
                        if norm(side) not in (norm(home), norm(away)):
                            continue
                        gap = (hp - ap if norm(side) == norm(home) else ap - hp) + line
                        minimum = 5
                    else:
                        if side not in ('Over', 'Under'):
                            continue
                        gap = (hp + ap - line) * (1 if side == 'Over' else -1)
                        minimum = 8
                    if gap < minimum:
                        continue
                    uid = keypick(target_day, home, away, kind, side, line)
                    tier, stake = confidence(gap, kind, min(h[2], a[2]))
                    p = dict(
                        id=uid, home=home, away=away, time=game['commence_time'],
                        market=kind, side=side, line=line, odds=int(odds), book=book['key'],
                        gap=round(gap, 2), projected=f'{ap:.1f}-{hp:.1f}',
                        games=min(h[2], a[2]), confidence=tier, stake=stake,
                        mode='paper', model_version='v3-baseline'
                    )
                    if uid not in best or odds > best[uid]['odds']:
                        best[uid] = p
        allgames.append(slate)
    ranked = sorted(best.values(), key=lambda x: (x['gap'] / (5 if x['market'] == 'spreads' else 8), x['odds']), reverse=True)
    chosen = []
    used = set()
    for p in ranked:
        g = keygame(target_day, p['home'], p['away'])
        if g in used:
            continue
        chosen.append(p)
        used.add(g)
        if len(chosen) == 10:
            break
    return chosen, allgames

def parlays(picks, ledger):
    from itertools import combinations
    eligible = [p for p in picks if p['confidence'] in ('Strong', 'Very strong', 'Exceptional') and p['gap'] >= (6 if p['market'] == 'spreads' else 10)]
    candidates = []
    for n in (2, 3):
        for combo in combinations(eligible, n):
            if len({p['book'] for p in combo}) != 1:
                continue
            if len({keygame(etday(p['time']), p['home'], p['away']) for p in combo}) != n:
                continue
            decimal = math.prod(dec_odds(p['odds']) for p in combo)
            score = sum(p['gap'] / (5 if p['market'] == 'spreads' else 8) for p in combo) / n
            candidates.append((score, n, combo, decimal))
    candidates.sort(key=lambda x: (x[1] == 2, x[0]), reverse=True)
    used = set()
    chosen = []
    for score, n, combo, decimal in candidates:
        if len(chosen) >= 2:
            break
        ids = sorted(p['id'] for p in combo)
        uid = hashlib.sha256('|'.join(ids).encode()).hexdigest()[:20]
        if uid in used:
            continue
        used.add(uid)
        item = {
            'id': uid,
            'legs': [{'id': p['id'], 'home': p['home'], 'away': p['away'], 'side': p['side'], 'line': p['line'], 'market': p['market'], 'odds': p['odds'], 'time': p['time']} for p in combo],
            'book': combo[0]['book'],
            'decimal_estimate': round(decimal, 4),
            'stake': 0.25 if n == 2 else 0.10,
            'status': 'pending',
            'created': NOW.isoformat(),
            'mode': 'paper',
            'experimental': True
        }
        chosen.append(item)
    existing = {p['id'] for p in ledger}
    for p in chosen:
        if p['id'] not in existing:
            ledger.append(p)
    return chosen

def grade_parlays(parlays, straight):
    byid = {p['id']: p for p in straight}
    for p in parlays:
        if p.get('status') != 'pending':
            continue
        statuses = [byid.get(x['id'], {}).get('status', 'pending') for x in p['legs']]
        if 'loss' in statuses:
            status = 'loss'
        elif 'pending' in statuses:
            continue
        elif all(x == 'push' for x in statuses):
            status = 'push'
        else:
            status = 'win'
        p['status'] = status
        active = [leg for leg, s in zip(p['legs'], statuses) if s != 'push']
        payout = math.prod(dec_odds(x['odds']) for x in active)
        p['profit'] = round(float(p['stake']) * (payout - 1) if status == 'win' else -float(p['stake']) if status == 'loss' else 0, 4)
        p['graded_at'] = NOW.isoformat()

def esc(x):
    return html.escape(str(x), quote=True)

def money(x):
    return f'${x:+.2f}'

def stats(items):
    settled = [p for p in items if p.get('status') in ('win', 'loss', 'push')]
    wins = sum(p['status'] == 'win' for p in settled)
    losses = sum(p['status'] == 'loss' for p in settled)
    pl = sum(float(p.get('profit', 0)) for p in settled)
    risk = sum(float(p.get('stake', 0)) for p in settled if p['status'] != 'push')
    return {
        'wins': wins, 'losses': losses, 'pushes': len(settled) - wins - losses,
        'pending': sum(p.get('status') == 'pending' for p in items),
        'pl': pl, 'roi': 100 * pl / risk if risk else None
    }

def badge(s):
    return f'<span class="badge {esc(str(s).lower().replace(" ", "-"))}">{esc(s)}</span>'

def table(headers, rows, empty):
    return '<div class="scroll"><table><thead><tr>' + ''.join(f'<th>{esc(h)}</th>' for h in headers) + '</tr></thead><tbody>' + (
        ''.join('<tr>' + ''.join(f'<td>{v}</td>' for v in row) + '</tr>' for row in rows) or
        f'<tr><td colspan="{len(headers)}" class="muted">{esc(empty)}</td></tr>'
    ) + '</tbody></table></div>'

def render(picks, slate, ledger, parlays, history, errors):
    today = NOW.date()
    yesterday = today - timedelta(days=1)
    def dated(p):
        return etday(p.get('time') or p.get('created'))
    allitems = ledger + parlays
    overall = stats(allitems)
    ys = stats([p for p in allitems if dated(p) == yesterday])
    ss = stats(ledger)
    ps = stats(parlays)
    def metric(label, value, detail=''):
        return f'<div class="metric"><span>{esc(label)}</span><strong>{esc(value)}</strong><small>{esc(detail)}</small></div>'
    cards = ''.join([
        metric('Paper bankroll', f'${100 + overall["pl"]:.2f}', 'Starting $100; 1u = $1'),
        metric('All-time P/L', money(overall['pl']), f'ROI {overall["roi"]:.1f}%' if overall['roi'] is not None else 'ROI n/a'),
        metric('Straight record', f'{ss["wins"]}-{ss["losses"]}-{ss["pushes"]}', f'{ss["pending"]} pending'),
        metric('Parlay record', f'{ps["wins"]}-{ps["losses"]}-{ps["pushes"]}', f'{ps["pending"]} pending')
    ])
    pr = []
    for p in picks:
        pr.append([
            esc(p['away'] + ' @ ' + p['home']),
            esc(p['market']),
            esc(p['side'] + ' ' + f'{p["line"]:+g}'),
            esc(f'{p["odds"]:+d}'),
            esc(p['book']),
            esc(f'{p["gap"]:.1f} pts'),
            badge(p['confidence']),
            esc(f'${p["stake"]:.2f}')
        ])
    yr = []
    for p in allitems:
        if dated(p) != yesterday:
            continue
        name = ('Parlay: ' + ', '.join(x['side'] for x in p['legs'])) if 'legs' in p else p['away'] + ' @ ' + p['home'] + ' | ' + p['side'] + ' ' + str(p['line'])
        final = ' / '.join(f'{p.get(k):g}' for k in ('final_away', 'final_home')) if 'final_away' in p else 'Awaiting final'
        yr.append([esc(name), badge(p['status']), esc(final), esc(f'${p["stake"]:.2f}'), esc(money(p.get('profit', 0))), esc(p.get('grade_note', ''))])
    par = []
    for p in sorted(parlays, key=lambda x: x.get('created', ''), reverse=True)[:12]:
        desc = '<br>'.join(esc(x['away'] + ' @ ' + x['home'] + ' | ' + x['side'] + ' ' + str(x['line'])) for x in p['legs'])
        par.append([desc, esc(p['book']), esc(f'{p["decimal_estimate"]:.2f}x estimated'), esc(f'${p["stake"]:.2f}'), badge(p['status']), esc(money(p.get('profit', 0)))])
    recent = []
    for days in (7, 30):
        s = stats([p for p in allitems if dated(p) and today - timedelta(days=days) <= dated(p) < today])
        recent.append(metric(f'Last {days} days', money(s['pl']), f'{s["wins"]}W / {s["losses"]}L / {s["pushes"]}P'))
    sl = []
    for g in slate:
        proj = g.get('projection') or 'Insufficient pregame data'
        pred_m = g.get('pred_margin')
        pred_t = g.get('pred_total')
        fd_s = g.get('fd_spread')
        fd_t = g.get('fd_total')
        detail_parts = [f'<strong>Projection:</strong> {esc(proj)}']
        if pred_m is not None and fd_s is not None:
            book_implied = -fd_s
            edge_s = abs(pred_m - book_implied)
            detail_parts.append(f'<strong>Spread:</strong> Model {pred_m:+.1f} vs FD {fd_s:+.1f} (diff {edge_s:.1f})')
        elif fd_s is not None:
            detail_parts.append(f'<strong>Spread:</strong> FD {fd_s:+.1f}')
        if pred_t is not None and fd_t is not None:
            edge_t = pred_t - fd_t
            detail_parts.append(f'<strong>Total:</strong> Model {pred_t:.1f} vs FD {fd_t:.1f} (diff {edge_t:+.1f})')
        elif fd_t is not None:
            detail_parts.append(f'<strong>Total:</strong> FD {fd_t:.1f}')
        lines_html = '<br>'.join(esc(x) for x in g['lines']) or 'No FanDuel lines'
        detail = '<br>'.join(detail_parts)
        sl.append(
            f'<details><summary>{esc(g["away"])} @ {esc(g["home"])}</summary>'
            f'<p>{detail}</p><p class="muted">{lines_html}</p></details>'
        )
    notes = '; '.join(errors) if errors else 'All available data sources processed.'
    acc = model_accuracy(history)
    acc_html = ''
    if acc and acc['spread_acc'] is not None:
        spark = ''
        if acc['rolling']:
            pts = acc['rolling'][-40:]
            w, h = 320, 48
            coords = ' '.join(f'{i * w / max(len(pts)-1, 1):.1f},{h - p * h:.1f}' for i, p in enumerate(pts))
            spark = f'<svg width="{w}" height="{h}" style="display:block;margin:10px 0"><polyline fill="none" stroke="#78c8ff" stroke-width="2" points="{coords}"/></svg>'
        acc_html = f'''
        <div class="grid" style="margin-top:16px">
          <div class="metric"><span>Games analyzed</span><strong>{acc["n"]}</strong><small>with walk-forward projections</small></div>
          <div class="metric"><span>Spread side accuracy</span><strong>{acc["spread_acc"]*100:.1f}%</strong><small>{acc["spread_n"]} decisive games</small></div>
          <div class="metric"><span>Total MAE</span><strong>{acc["total_mae"]:.1f}</strong><small>{acc["total_within_8"]*100:.0f}% within 8 pts</small></div>
        </div>
        <p class="muted" style="margin-top:12px">Rolling spread side accuracy (50-game windows):</p>
        {spark}
        '''
    css = '''<style>:root{color-scheme:dark;--bg:#0b1220;--panel:#172338;--text:#ecf3ff;--muted:#afc1d8;--line:#34445d;--accent:#78c8ff}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 system-ui,Arial,sans-serif}main{max-width:1180px;margin:auto;padding:18px}header{padding:22px 0}h1{font-size:clamp(1.7rem,4vw,2.5rem);margin:0}h2{margin:0 0 12px;color:var(--accent)}section{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:20px;margin:18px 0;box-shadow:0 8px 25px #0002}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.metric{padding:16px;border:1px solid var(--line);border-radius:12px;background:#101c30}.metric span,.metric small{display:block;color:var(--muted)}.metric strong{display:block;font-size:1.6rem;margin:4px 0}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;min-width:680px}th,td{text-align:left;padding:10px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--accent);font-size:.85rem}tr:hover td{background:#ffffff08}.badge{display:inline-block;padding:3px 9px;border-radius:20px;background:#3b4961;color:#f2f5fa;white-space:nowrap}.win,.exceptional,.very-strong{background:#164f3c;color:#a7f3ce}.loss,.low{background:#652d37;color:#ffd1d7}.strong{background:#19556b;color:#b2e8ff}.moderate,.pending{background:#66501f;color:#ffe2a0}.push{background:#41465e;color:#e5e7ff}.muted,small{color:var(--muted)}details{padding:12px 0;border-bottom:1px solid var(--line)}summary{cursor:pointer;font-weight:600}summary span{display:block;font-weight:400}a{color:var(--accent)}.alert{border-left:4px solid #e5b35c;padding:10px 14px;background:#4d3b1c44;border-radius:6px}@media(prefers-color-scheme:light){:root{color-scheme:light;--bg:#f3f6fb;--panel:white;--text:#17243a;--muted:#52647c;--line:#d6e0ed;--accent:#135e93}.metric{background:#f6f9fd}.badge{color:#fff}.win,.exceptional,.very-strong{color:#fff}.loss,.low{color:#fff}.strong{color:#fff}.moderate,.pending{color:#fff}}</style>'''
    body = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NCAAB Edges v3</title>{css}</head><body><main><header><h1>NCAAB Edges <span style="color:var(--accent)">v3</span></h1><p class="muted">Updated {esc(NOW.strftime('%b %d, %Y %I:%M %p'))} ET · Paper-only research dashboard · No wagers placed</p></header><div class="grid">{cards}</div><section><h2>Today's qualified watchlist</h2><p class="muted">Up to 10 picks, one per game. Thresholds: spreads ≥5 points, totals ≥8 points. Stakes are heuristic, not calibrated probabilities. 1 unit = $1; maximum $1 per straight pick.</p>{table(['Game','Market','Selection','Odds','Book','Edge','Tier','Paper stake'],pr,'No upcoming picks meet the screening rules.')}</section><section><h2>Yesterday · {yesterday}</h2><div class="grid">{metric('Yesterday P/L',money(ys['pl']))}{metric('Yesterday record',f'{ys["wins"]}W / {ys["losses"]}L / {ys["pushes"]}P',f'{ys["pending"]} pending')}</div>{table(['Selection','Result','Final away / home','Stake','P/L','Note'],yr,'No selections were recorded yesterday. Missing historical selections are not invented.')}</section><section><h2>Parlay lab · experimental</h2><p class="alert">Maximum 3 legs, 2 suggestions/day, distinct games and one sportsbook. Only strong+ selections. Combined prices are mathematical estimates, not confirmed sportsbook quotes. No verified positive EV or calibrated parlay win probability.</p>{table(['Legs','Book','Combined price','Paper stake','Status','P/L'],par,'No eligible parlays.')}</section><section><h2>Performance history</h2><div class="grid">{''.join(recent)}{metric('Straight P/L',money(ss['pl']))}{metric('Parlay P/L',money(ps['pl']))}{metric('Completed games stored',len(history),'Walk-forward projections when possible')}</div><p class="muted">Paper stakes are frozen when logged. Historical games without archived odds train/evaluate score predictions only, never reconstructed bets.</p></section><section><h2>All games & sportsbook lines</h2><p class="muted">Expand a matchup to see the model projection, FanDuel spread and total, and the difference. Only upcoming games are shown.</p>{''.join(sl) or '<p>No upcoming games returned.</p>'}</section><section><h2>Data status</h2><p>{esc(notes)}</p>{acc_html}<p class="muted">Baseline scoring-average model retained for continuity. Opponent-adjusted efficiency and calibrated probabilities require additional validated data; confidence tiers are exploratory. GitHub Actions must commit JSON history files to persist them.</p></section></main></body></html>'''
    (ROOT / 'index.html').write_text(body, encoding='utf-8')

def main():
    errors = []
    today = NOW.date()
    ledger = load('paper_ledger.json', [])
    parlay_ledger = load('parlay_ledger.json', [])
    history = load('game_history.json', [])
    ledger = [p for p in ledger if not etday(p.get('time')) or etday(p.get('time')) > CUTOFF]
    parlay_ledger = [p for p in parlay_ledger if not etday(p.get('time') or p.get('created')) or etday(p.get('time') or p.get('created')) > CUTOFF]
    schedule = None
    box = None
    api = []
    try:
        schedule = fetch(SCHEDULE)
    except Exception as e:
        errors.append('Schedule unavailable: ' + str(e))
    try:
        box = fetch(BOX)
    except Exception as e:
        errors.append('Boxscores unavailable: ' + str(e))
    if schedule is not None:
        try:
            grade_pending(ledger, games_from_schedule(schedule))
        except Exception as e:
            errors.append('Grading unavailable: ' + str(e))
    if schedule is not None and box is not None:
        try:
            games = historical_games(schedule, today)
            existing = {g['key'] for g in history}
            history.extend(historical_predictions(games, box_rows(box, today), existing))
        except Exception as e:
            errors.append('Historical predictions unavailable: ' + str(e))
    grade_parlays(parlay_ledger, ledger)
    try:
        key = os.getenv('ODDS_API_KEY')
        if not key:
            raise ValueError('ODDS_API_KEY is not set')
        resp = requests.get(
            'https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds',
            params={
                'apiKey': key,
                'regions': 'us',
                'markets': 'spreads,totals',
                'oddsFormat': 'american',
                'bookmakers': 'fanduel'
            },
            timeout=30,
            headers=HEADERS
        )
        resp.raise_for_status()
        api = resp.json()
        if not isinstance(api, list):
            raise ValueError('Unexpected odds API response')
    except Exception as e:
        errors.append('Odds unavailable: ' + str(e))
    r = {}
    if box is not None:
        try:
            r = ratings(box_rows(box, today), today)
        except Exception as e:
            errors.append('Ratings unavailable: ' + str(e))
    target = today + timedelta(days=1)
    picks, slate = eligible_picks(api, r, target)
    existing = {p['id'] for p in ledger}
    daily_risk = sum(float(p.get('stake', 0)) for p in ledger if etday(p.get('time')) == target)
    new = []
    for p in picks:
        if p['id'] in existing:
            continue
        if etday(p.get('time')) and etday(p.get('time')) <= CUTOFF:
            continue
        if daily_risk + p['stake'] > 5:
            continue
        p.update(status='pending', created=NOW.isoformat())
        ledger.append(p)
        existing.add(p['id'])
        new.append(p)
        daily_risk += p['stake']
    todays_parlays = parlays(new, parlay_ledger)
    for p in todays_parlays:
        if daily_risk + p['stake'] > 5:
            parlay_ledger.remove(p)
        else:
            daily_risk += p['stake']
    save('paper_ledger.json', ledger)
    save('parlay_ledger.json', parlay_ledger)
    save('game_history.json', history)
    render(picks, slate, ledger, parlay_ledger, history, errors)
    print(f'Generated index.html; {len(picks)} watchlist candidates, {len(new)} new paper picks, {len(history)} historical games; issues: {errors}')

if __name__ == '__main__':
    main()