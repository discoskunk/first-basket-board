"""Build today's First Basket board.

  python run.py                       today's slate (US Eastern date)
  python run.py --date 2026-12-26     another date
  python run.py --lineups my.json     use your own lineups file

Odds need the environment variable ODDS_API_KEY (the-odds-api.com). Without it the board still builds.
"""
import argparse, collections, datetime as dt, json, os, sys
from zoneinfo import ZoneInfo
from engine import *

HERE = os.path.dirname(os.path.abspath(__file__))
ET = ZoneInfo("America/New_York")
ABBR = {"NYK": "NY", "SAS": "SA", "GSW": "GS", "NOP": "NO", "UTA": "UTAH", "WAS": "WSH", "PHO": "PHX", "BRK": "BKN"}
SHOW = {"NY": "NYK", "SA": "SAS", "GS": "GSW", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS"}
YES = {"yes", "over"}


def rotowire():
    """Expected or confirmed lineups: {ESPN abbr: {"status":…, "players":[[slot, name, tag], …]}}"""
    from bs4 import BeautifulSoup
    r = requests.get("https://www.rotowire.com/basketball/nba-lineups.php", timeout=40,
                     headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    out = {}
    for g in BeautifulSoup(r.text, "html.parser").select("div.lineup"):
        ab = [a.get_text(strip=True) for a in g.select(".lineup__abbr")]
        for a, ul in zip(ab, g.select("ul.lineup__list")):
            players = []
            for li in ul.select("li.lineup__player")[:5]:
                link, pos, tag = li.find("a"), li.select_one(".lineup__pos"), li.select_one(".lineup__inj")
                if link and pos:
                    players.append([pos.get_text(strip=True), link.get("title") or link.get_text(strip=True),
                                    tag.get_text(strip=True) if tag else ""])
            if [p[0] for p in players] == SLOTS:
                st = ul.select_one(".lineup__status")
                ok = "confirmed" in (st.get_text(" ", strip=True).lower() if st else "")
                out[ABBR.get(a, a)] = {"status": "Confirmed" if ok else "Expected", "players": players}
    return out


def get_odds(games, cfg):
    """First-basket prices for each shortlisted player. One credit per game per run with up to 10 books."""
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key:
        return "off", "No odds key connected"
    api, left = "https://api.the-odds-api.com/v4/sports/basketball_nba/", None
    def call(path, **q):
        try:
            r = requests.get(api + path, params={"apiKey": key, **q}, timeout=30)
        except requests.RequestException as e:
            raise RuntimeError(type(e).__name__) from None      # never print the URL: it holds the key
        if r.status_code != 200:
            raise RuntimeError(f"odds service answered {r.status_code}")
        return r
    try:
        events = call("events").json()
        for g in games:
            if not g["targets"] or g["started"]:
                continue
            tip = dt.datetime.fromisoformat(g["time"])
            ev = [e for e in events if e["home_team"].split()[-1] == g["home"]["name"].split()[-1]
                  and e["away_team"].split()[-1] == g["away"]["name"].split()[-1]
                  and abs((dt.datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) - tip)
                          .total_seconds()) < 6 * 3600]
            if not ev:
                continue
            r = call(f"events/{ev[0]['id']}/odds", bookmakers=",".join(cfg["books"]),
                     markets="player_first_basket", oddsFormat="american")
            left = r.headers.get("x-requests-remaining", left)
            for b in r.json().get("bookmakers", []):
                for m in b["markets"]:
                    for o in m["outcomes"]:
                        who = o.get("description") if str(o.get("name", "")).lower() in YES else o.get("name")
                        for t in g["targets"]:
                            if norm(who) == norm(t["name"]):
                                t["odds"][b["title"]] = o["price"]
        n = sum(len(t["odds"]) for g in games for t in g["targets"])
        note = f"{n} prices" if n else "No first-basket prices posted yet"
        return "ok" if n else "empty", note + (f", {left} credits left this month" if left else "")
    except Exception as e:
        return "error", f"Odds pull failed: {e}" if isinstance(e, RuntimeError) else "Odds pull failed"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date"), ap.add_argument("--lineups"), ap.add_argument("--cache", default="cache")
    ap.add_argument("--no-download", action="store_true"), ap.add_argument("--out", default="site")
    a = ap.parse_args()
    cfg = json.load(open(os.path.join(HERE, "config.json")))
    if cfg.get("paid_plan"):
        cfg["books"] += cfg.get("paid_books", [])
    now = dt.datetime.now(ET)
    day = a.date or now.date().isoformat()
    y, m = int(day[:4]), int(day[5:7])
    season = y + 1 if m >= 9 else y
    years = [season - 2, season - 1, season]
    pbp, box, H = load(years, a.cache, None if a.no_download else season)
    sched = pd.read_parquet(fetch("sched", season, a.cache, not a.no_download))
    pbp, box = pbp[pbp.game_date < day], box[box.game_date < day]
    st = tag_slots(box, H)
    G, T = opening(pbp, st, box)
    Gs, Ts = G[G.season == season], T[T.season == season]
    names = box.drop_duplicates("athlete_id", keep="last").set_index("athlete_id").athlete_display_name.to_dict()
    last_team = box.sort_values("game_date").drop_duplicates("athlete_id", keep="last")
    ids = collections.defaultdict(list)
    for i, n, t in zip(last_team.athlete_id, last_team.athlete_display_name, last_team.team_id):
        ids[norm(n)].append((i, int(t)))

    lineups, src = {}, "Last game's starters"
    if a.lineups:
        lineups, src = json.load(open(a.lineups)), "RotoWire"
    else:
        try:
            lineups = rotowire()
            src = "RotoWire" if lineups else src
        except Exception as e:
            print("RotoWire unavailable, using last starters:", type(e).__name__)

    weight = {season: 1, season - 1: .4, season - 2: .16}
    sw = st.assign(w=st.season.map(weight)).groupby("athlete_id").w.sum()
    # Only games a player started count toward his shares
    started = set(zip(st.game_id, st.athlete_id))
    TT = T.assign(w=T.season.map(weight))
    mk = TT[[k in started for k in zip(TT.game_id, TT.p)]].groupby("p").w.sum()
    fs = TT[[k in started for k in zip(TT.game_id, TT.shot_p)]].groupby("shot_p").w.sum()
    cs = st[st.season == season]
    jumps = pd.concat([Gs.tw, Gs.tl]).value_counts()
    old_jumps = pd.concat([G.tw, G.tl]).value_counts()

    def player(i, name, slot, tag, tid):
        g = set(cs[cs.athlete_id == i].game_id) if i else set()
        mine = Ts[Ts.game_id.isin(g)]
        made = mine[mine.p == i]
        s, k, f = (float(x.get(i, 0)) if i else 0 for x in (sw, mk, fs))
        return dict(id=int(i) if i else None, name=names.get(i, name), slot=slot, tag=tag, starts=len(g),
                    shot=int((mine.shot_p == i).sum()), first=len(made), game=int(made.won.sum()),
                    types={t: int((made.kind == t).sum()) for t in ("3P", "Dunk", "Layup", "Other")},
                    share=((k + 2.4) / (s + 12) + (f + 2.4) / (s + 12)) / 2)

    def team(row, side):
        tid, ab = int(row[side + "_id"]), row[side + "_abbreviation"]
        t = Ts[Ts.team == tid]
        lu = lineups.get(ab)
        if lu:
            pl = []
            for slot, n, tag in lu["players"]:
                c = ids.get(norm(n), [])
                i = next((i for i, tt in c if tt == tid), c[0][0] if c else None)
                if i is None:
                    print("No match for", n, ab)
                pl.append(player(i, n, slot, tag, tid))
            status = lu["status"]
        else:
            d = cs[cs.team_id == tid].sort_values("game_date")
            d = d[d.game_id == d.game_id.iloc[-1]] if len(d) else d
            pl = [player(int(r.athlete_id), r.athlete_display_name, r.slot, "", tid)
                  for r in d.sort_values("n").itertuples()]
            status = "Last starters"
        tot = sum(p["share"] for p in pl) or 1
        for p in pl:
            p["share"] = p["share"] / tot
        j = max(pl, key=lambda p: (jumps.get(p["id"], 0), old_jumps.get(p["id"], 0), p["slot"] == "C")) if pl else None
        opp = Ts[Ts.opp == tid]
        n, tot = allowed(Gs, tid)
        cnt = lambda d: {s: int((d.slot == s).sum()) for s in SLOTS}
        return dict(id=tid, abbr=SHOW.get(ab, ab), name=row[side + "_name"], color=str(row[side + "_color"]),
                    games=len(t), scored_first=int(t.won.sum()), fga=round(float(t.fga.mean()), 1) if len(t) else None,
                    fga_raw=float(t.fga.mean()) if len(t) else 0,
                    shot_made=int(t.shot_made.sum()), jumper=j["name"] if j else "", jid=j["id"] if j else None,
                    tip=tip_record(G, j["id"]) if j and j["id"] else (0, 0), allowed=n, allowed_n=tot,
                    opp_first=cnt(opp), opp_n=len(opp), scored=cnt(t), lineup=pl, status=status)

    games = []
    s = sched[(sched.game_date.astype(str).str[:10] == day) & sched.home_id.astype(int).between(1, 30)]
    for _, r in s.sort_values("date").iterrows():
        A, B = team(r, "away"), team(r, "home")
        tip = dt.datetime.fromisoformat(str(r["date"]).replace("Z", "+00:00")).astimezone(ET)
        hh = h2h(G, A["jid"], B["jid"])
        ts = [dict(first=t["scored_first"] / max(1, t["games"]), fga=t["fga_raw"], made=t["shot_made"] / max(1, t["games"]))
              for t in (A, B)]
        side, step, votes = decide(A["tip"], B["tip"], hh, *ts)
        ra, rb = ((t["tip"][0] + 5) / (sum(t["tip"]) + 10) for t in (A, B))
        pa = ra * (1 - rb) / (ra * (1 - rb) + rb * (1 - ra))
        for t, p in ((A, pa), (B, 1 - pa)):
            for q in t["lineup"]:
                q["est"] = round((.5 + .366 * (p - .5)) * q.pop("share") * .985, 4)
        targets, slots = [], []
        if side:
            me, opp = (A, B) if side == "a" else (B, A)
            slots = top_slots(opp["allowed"])
            best = max(me["lineup"], key=lambda p: p["est"], default=None)
            for p in me["lineup"]:
                fit = p["slot"] in slots
                if fit or p is best:
                    targets.append(dict(p, team=me["abbr"], fit=fit, best=p is best, odds={}))
            targets.sort(key=lambda p: (not p["fit"], -p["est"]))
        games.append(dict(time=tip.isoformat(), started=tip < now, away=A, home=B, h2h=hh, side=side, step=step, votes=votes,
                          slots=slots, targets=targets))
    status, note = get_odds(games, cfg)
    bt = json.load(open(os.path.join(HERE, "backtest.json")))
    data = dict(date=day, built=now.isoformat(timespec="minutes"), through=str(pbp.game_date.max()), lineups=src,
                season=f"{season-1}\u2013{season%100:02d}", odds=status, odds_note=note, books=cfg["books"],
                backtest=bt, games=games)
    os.makedirs(a.out, exist_ok=True)
    clean = lambda o: o.item() if hasattr(o, "item") else str(o)
    js = json.dumps(data, default=clean, separators=(",", ":"))
    json.dump(json.loads(js), open(os.path.join(a.out, "data.json"), "w"), indent=1)
    html = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html.replace("/*DATA*/null", js.replace("<", "\\u003c")))
    for g in games:
        print(f"{g['away']['abbr']} @ {g['home']['abbr']}: {g['away']['jumper']} {g['away']['tip']} vs "
              f"{g['home']['jumper']} {g['home']['tip']}, h2h {g['h2h']} -> {g['side']} by {g['step']} {g['votes']} {g['slots']}",
              [(t['name'], t['slot'], t['est'], 'fit' * t['fit'], 'best' * t['best'], t['odds']) for t in g["targets"]])
    print("Lineups:", src, "| data through", data["through"], "| odds:", note)
    if not games:
        print("No NBA games on", day)


if __name__ == "__main__":
    main()
