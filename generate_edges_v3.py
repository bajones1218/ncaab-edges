"""NCAAB conservative paper-betting watchlist. pip install requests pandas pyarrow"""
import os,json,re,html
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from io import BytesIO
import requests,pandas as pd
ROOT=Path(__file__).resolve().parent
ET=ZoneInfo('America/New_York')
SEASON=os.getenv('NCAAB_SEASON',str(datetime.now(ET).year + (datetime.now(ET).month >= 7)))
BOX=f'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_team_boxscores/team_box_{SEASON}.parquet'
SCHEDULE=f'https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_schedules/mbb_schedule_{SEASON}.parquet'
ALIASES={'uconn':'connecticut','unc':'north carolina','usc':'southern california','lsu':'louisiana state','ole miss':'mississippi','pitt':'pittsburgh','byu':'brigham young','nc state':'north carolina state'}
def norm(s):
 s=re.sub(r'[^a-z0-9 ]','',str(s).lower());s=re.sub(r'\s+',' ',s).strip();return ALIASES.get(s,s)
def fetch(url):
 r=requests.get(url,timeout=45)
 if r.status_code in (403,404) and 'team_box_' in url:
  r=requests.get(f'https://raw.githubusercontent.com/sportsdataverse/hoopR-mbb-data/main/mbb/team_box/parquet/team_box_{SEASON}.parquet',timeout=45)
 r.raise_for_status();return pd.read_parquet(BytesIO(r.content))
def localdate(x):return datetime.fromisoformat(str(x).replace('Z','+00:00')).astimezone(ET).date()
def ratings(df,today):
 needed={'game_date','team_display_name','team_score','opponent_team_score','season_type'}
 if not needed.issubset(df.columns):raise ValueError('Boxscore schema mismatch: '+str(needed-set(df.columns)))
 d=df.copy();d['day']=pd.to_datetime(d.game_date,utc=True,errors='coerce').dt.tz_convert(ET).dt.date
 d=d[(d.day<today)&(d.season_type==2)]
 out={}
 for name,g in d.groupby('team_display_name'):
  if len(g)<8:continue
  a=pd.to_numeric(g.team_score,errors='coerce');b=pd.to_numeric(g.opponent_team_score,errors='coerce')
  if a.notna().sum()<8 or b.notna().sum()<8:continue
  key=norm(name)
  if key in out:out.pop(key);continue
  out[key]=(a.mean(),b.mean(),len(g))
 return out
def grade(p,h,a):
 if p['market']=='totals':delta=(h+a-p['line'])*(1 if p['side']=='Over' else -1)
 else:delta=(h-a if norm(p['side'])==norm(p['home']) else a-h)+p['line']
 return 'push' if delta==0 else 'win' if delta>0 else 'loss'
def main():
 now=datetime.now(ET);today=now.date();path=ROOT/'paper_ledger.json'
 ledger=json.loads(path.read_text()) if path.exists() else []
 errors=[];picks=[];all_games=[];r={};resp=None
 try:
  d=fetch(SCHEDULE);required={'date','home_name','away_name','home_score','away_score'}
  if not required.issubset(d.columns):raise ValueError('Schedule schema mismatch: '+str(required-set(d.columns)))
  d['day']=pd.to_datetime(d.date,utc=True,errors='coerce').dt.tz_convert(ET).dt.date
  games={}
  for _,g in d.iterrows():games.setdefault((str(g.day),norm(g.home_name),norm(g.away_name)),[]).append(g)
  for p in ledger:
   if p['status']!='pending':continue
   found=games.get((str(localdate(p['time'])),norm(p['home']),norm(p['away'])),[])
   if len(found)!=1:continue
   g=found[0]
   if pd.isna(g.home_score) or pd.isna(g.away_score):continue
   p['status']=grade(p,float(g.home_score),float(g.away_score))
   odds=p['odds'];stake=p['stake'];p['profit']=round(stake*(100/abs(odds) if odds<0 else odds/100) if p['status']=='win' else -stake if p['status']=='loss' else 0,4)
 except Exception as e:errors.append('Grading unavailable: '+str(e))
 try:
  key=os.getenv('ODDS_API_KEY')
  if not key:raise ValueError('ODDS_API_KEY not set')
  resp=requests.get('https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds',params={'apiKey':key,'regions':'us','markets':'spreads,totals','oddsFormat':'american','bookmakers':'draftkings,fanduel'},timeout=30);resp.raise_for_status()
  try:r=ratings(fetch(BOX),today)
  except Exception as e:errors.append('Statistics unavailable: '+str(e))
  best={}
  for game in resp.json():
   if localdate(game['commence_time'])!=today:continue
   home,away=game['home_team'],game['away_team'];h=r.get(norm(home));a=r.get(norm(away))
   if not h or not a:continue
   hp=(h[0]+a[1])/2+1.5;ap=(a[0]+h[1])/2-1.5
   for book in game.get('bookmakers',[]):
    if book.get('key') not in ('draftkings','fanduel'):continue
    for market in book.get('markets',[]):
     kind=market.get('key')
     if kind not in ('spreads','totals'):continue
     for o in market.get('outcomes',[]):
      side=o.get('name');line=o.get('point');odds=o.get('price')
      if line is None or not isinstance(odds,(int,float)) or odds==0:continue
      if kind=='spreads':
       if norm(side) not in (norm(home),norm(away)):continue
       gap=(hp-ap if norm(side)==norm(home) else ap-hp)+line;minimum=5
      else:
       if side not in ('Over','Under'):continue
       gap=(hp+ap-line)*(1 if side=='Over' else -1);minimum=8
      if gap<minimum:continue
      uid='|'.join([str(game['id']),kind,norm(side),str(line)])
      p=dict(id=uid,home=home,away=away,time=game['commence_time'],market=kind,side=side,line=line,odds=odds,book=book['key'],gap=round(gap,1),projected=f'{ap:.1f}-{hp:.1f}',games=min(h[2],a[2]))
      if uid not in best or (odds>best[uid]['odds']):best[uid]=p
  picks=sorted(best.values(),key=lambda p:p['gap'],reverse=True)
  known={p['id'] for p in ledger}
  for p in picks[:10]:
   if p['id'] not in known:ledger.append(dict(p,status='pending',stake=0.5,created=now.isoformat(),mode='paper'))
 except Exception as e:errors.append('Watchlist unavailable: '+str(e))
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(ledger,indent=2));temp.replace(path)
 pnl=sum(p.get('profit',0) for p in ledger)
 rows=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in [p['away']+' @ '+p['home'],p['side'],p['line'],p['odds'],p['book'],p['gap'],p['projected']])+'</tr>' for p in picks)
 page='<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NCAAB Edges v2</title><style>body{background:#101722;color:#edf2f7;font:16px system-ui;max-width:1000px;margin:auto;padding:20px}section{background:#1c2938;padding:18px;border-radius:12px;margin:15px 0}h1,h2{color:#9bd1ff}table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #526074;text-align:left}div{overflow-x:auto}</style></head><body><h1>NCAAB Edges v2</h1><section><h2>Paper performance</h2>{stats}</section><section><h2>Ranked projection differences</h2><p>Ranked by projected point gap. Suggested REAL-MONEY stake: 0u until validated. Paper tracking uses 0.5u ($0.50). No wagers are placed.</p><div><table><tr><th>Game</th><th>Side</th><th>Line</th><th>Odds</th><th>Book</th><th>Gap (pts)</th><th>Projection away-home</th></tr>{rows}</table></div></section><p>{errors}</p></body></html>'
 page=page.replace("{stats}",html.escape(f'As of {now:%Y-%m-%d %H:%M} ET | $100 initial | Paper P/L ${pnl:.2f} | Wins {sum(p["status"]=="win" for p in ledger)} | Losses {sum(p["status"]=="loss" for p in ledger)} | Pushes {sum(p["status"]=="push" for p in ledger)} | Pending {sum(p["status"]=="pending" for p in ledger)}')).replace("{rows}",rows or '<tr><td colspan="7">No qualified games</td></tr>').replace("{errors}",html.escape('; '.join(errors)))
 # Include every sportsbook game, even when insufficient data prevents projection.
 try:
  for g in (resp.json() if resp is not None else []):
   if localdate(g['commence_time'])!=today:continue
   home,away=g['home_team'],g['away_team'];h=r.get(norm(home));a=r.get(norm(away))
   if h and a:
    hp=(h[0]+a[1])/2+1.5;ap=(a[0]+h[1])/2-1.5
    projection=f'{away} {ap:.1f}, {home} {hp:.1f}; total {hp+ap:.1f}; margin {hp-ap:+.1f}'
   else:projection='Insufficient team data'
   lines=[]
   for b in g.get('bookmakers',[]):
    if b.get('key') not in ('draftkings','fanduel'):continue
    for m in b.get('markets',[]):
     if m.get('key') not in ('spreads','totals'):continue
     for o in m.get('outcomes',[]):
      lines.append(f"{o.get('name')} {o.get('point')} ({o.get('price')}, {b.get('key')})")
   all_games.append('<section><h3>'+html.escape(away+' @ '+home)+'</h3><p>'+html.escape(projection)+'</p><p>'+html.escape(' | '.join(lines))+'</p></section>')
 except Exception as e:errors.append('Full slate unavailable: '+str(e))
 page=page.replace('</body>', '<h2>All games: projected scores, totals, spreads and sportsbook over/unders</h2>'+''.join(all_games)+'</body>')
 (ROOT/'index.html').write_text(page)
 print('Dashboard generated:',len(picks),'watchlist entries;',len(ledger),'tracked entries;',errors)
if __name__=='__main__':main()