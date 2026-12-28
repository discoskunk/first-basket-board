"""Data loading and the First Basket rule. Shared by the daily run and the backtest."""
import os, re, time, unicodedata
import numpy as np, pandas as pd, requests

BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/"
PATHS = {"pbp": "espn_nba_pbp/play_by_play_{y}.parquet",
         "box": "espn_nba_player_boxscores/player_box_{y}.parquet",
         "sched": "espn_nba_schedules/nba_schedule_{y}.parquet",
         "rosters": "espn_nba_rosters/rosters_{y}.parquet"}
SLOTS = ["PG", "SG", "SF", "PF", "C"]
PBP_COLS = ["game_id", "order_index", "game_date", "period_number", "clock_display_value", "type_text", "text",
            "team_id", "home_team_id", "away_team_id", "season_type", "athlete_id_1", "is_jump_ball", "is_made_shot",
            "is_missed_shot", "points_attempted", "shot_family", "jump_ball_winner_player_id",
            "jump_ball_loser_player_id"]


def fetch(kind, year, cache, fresh=False):
    """Download one season file. The current season is refetched; old seasons are kept."""
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, f"{kind}_{year}.parquet")
    if fresh or not os.path.exists(path):
        for attempt in range(3):
            try:
                r = requests.get(BASE + PATHS[kind].format(y=year), timeout=180)
                r.raise_for_status()
                if r.content[:4] != b"PAR1":
                    raise ValueError("not a parquet file")
                with open(path, "wb") as f:
                    f.write(r.content)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5)
    return path


def norm(name):
    """Name key that survives accents, dots, suffixes and case."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    return " ".join(w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv", "v"))


def inches(h):
    m = re.match(r"\s*(\d+)'\s*(\d+)", str(h))
    return int(m[1]) * 12 + int(m[2]) if m else np.nan


def load(years, cache, fresh_year=None):
    P, B, H = [], [], {}
    for y in years:
        f = y == fresh_year
        P.append(pd.read_parquet(fetch("pbp", y, cache, f), columns=PBP_COLS).assign(season=y))
        b = pd.read_parquet(fetch("box", y, cache, f), columns=[
            "game_id", "game_date", "season_type", "athlete_id", "athlete_display_name", "team_id",
            "team_abbreviation", "team_short_display_name", "minutes", "rebounds", "assists", "blocks", "starter",
            "athlete_position_abbreviation"])
        B.append(b.assign(season=y))
        try:
            r = pd.read_parquet(fetch("rosters", y, cache, f))
            H.update({int(i): inches(h) for i, h in zip(r.athlete_id, r.height) if inches(h) == inches(h)})
        except Exception:
            pass                                    # heights only refine position slots
    pbp, box = pd.concat(P), pd.concat(B)
    for d in (pbp, box):
        d["game_date"] = d.game_date.astype(str).str[:10]
        d["game_id"] = d.game_id.astype("int64")
    # Real NBA teams only (ids 1-30): drops All-Star games
    pbp = pbp[pbp.home_team_id.between(1, 30) & pbp.away_team_id.between(1, 30)]
    box = box[box.team_id.between(1, 30) & box.athlete_id.notna()].copy()
    box["athlete_id"] = box.athlete_id.astype("int64")
    return pbp.sort_values(["game_date", "game_id", "order_index"]), box, H


def tag_slots(box, heights):
    """Give each game's five starters PG/SG/SF/PF/C from listed position, height, assists and rebounds."""
    a = box.groupby("athlete_id")[["minutes", "rebounds", "assists", "blocks"]].sum()
    m = a.minutes.clip(lower=1) + 200
    big = .2 * (a.rebounds + 40) / m * 36 - .66 * (a.assists + 20) / m * 36
    s = box[box.starter == True].copy()
    base = {"PG": -2, "G": 0, "SG": 1, "SF": 4, "F": 5, "PF": 6, "C": 12}
    s["size"] = (s.athlete_position_abbreviation.map(base).fillna(3)
                 + s.athlete_id.map(heights).fillna(78).sub(78) * .7 + s.athlete_id.map(big).fillna(0))
    s = s.sort_values(["game_id", "team_id", "size"])
    s["n"] = s.groupby(["game_id", "team_id"]).cumcount()
    s["slot"] = s.n.map(dict(enumerate(SLOTS)))
    return s.dropna(subset=["slot"])


def shot_type(r):
    if r.points_attempted == 3:
        return "3P"
    return {"dunk": "Dunk", "layup": "Layup"}.get(r.shot_family, "Other")


def opening(pbp, starters, box):
    """One row per game: opening tip, first field goal. One row per team-game: first shot, first make."""
    team_of = {(g, a): t for g, a, t in zip(box.game_id, box.athlete_id, box.team_id)}
    slot_of = {(g, a): s for g, a, s in zip(starters.game_id, starters.athlete_id, starters.slot)}
    q1 = pbp[pbp.period_number == 1]
    tip = q1[(q1.is_jump_ball == True) & q1.clock_display_value.astype(str).str.match(r"12:00|11:5")]
    tip = tip.drop_duplicates("game_id").set_index("game_id")
    fga = pbp[(pbp.is_made_shot == True) | (pbp.is_missed_shot == True)].copy()
    fga["made"] = fga.is_made_shot == True
    fga["n"] = fga.groupby(["game_id", "team_id"]).cumcount() + 1
    made = fga[fga.made]
    first = made.drop_duplicates("game_id").set_index("game_id")
    shot1 = fga[fga.n == 1].set_index(["game_id", "team_id"])
    make1 = made.drop_duplicates(["game_id", "team_id"]).set_index(["game_id", "team_id"])
    meta = pbp.drop_duplicates("game_id").set_index("game_id")
    G, T = [], []
    i = lambda x: int(x) if pd.notna(x) else None
    for g, m in meta.iterrows():
        if g not in first.index:
            continue
        f = first.loc[g]
        w = l = None
        if g in tip.index:
            w, l = i(tip.at[g, "jump_ball_winner_player_id"]), i(tip.at[g, "jump_ball_loser_player_id"])
        ft, fp = i(f.team_id), i(f.athlete_id_1)
        G.append(dict(game_id=g, date=m.game_date, season=m.season, type=m.season_type, home=int(m.home_team_id),
                      away=int(m.away_team_id), tw=w, tl=l, tw_team=team_of.get((g, w)), tl_team=team_of.get((g, l)),
                      f_team=ft, f_player=fp, f_slot=slot_of.get((g, fp)), f_type=shot_type(f)))
        for t, o in ((int(m.home_team_id), int(m.away_team_id)), (int(m.away_team_id), int(m.home_team_id))):
            if (g, t) not in make1.index or (g, t) not in shot1.index:
                continue
            k, s1 = make1.loc[(g, t)], shot1.loc[(g, t)]
            T.append(dict(game_id=g, date=m.game_date, season=m.season, team=t, opp=o, won=ft == t,
                          p=i(k.athlete_id_1), slot=slot_of.get((g, i(k.athlete_id_1))), kind=shot_type(k),
                          fga=int(k.n), shot_p=i(s1.athlete_id_1), shot_made=bool(s1.made)))
    return pd.DataFrame(G), pd.DataFrame(T)


# ---------- the rule ----------
def tip_record(G, a):
    return int((G.tw == a).sum()), int((G.tl == a).sum())


def h2h(G, a, b):
    return int(((G.tw == a) & (G.tl == b)).sum()), int(((G.tw == b) & (G.tl == a)).sum())


def allowed(Gs, team):
    """Position shares of the game's first basket when `team` gave it up. Gs = this season's games."""
    x = Gs[((Gs.home == team) | (Gs.away == team)) & (Gs.f_team != team)]
    n = {s: int((x.f_slot == s).sum()) for s in SLOTS}
    return n, len(x)


def top_slots(counts):
    m = max(counts.values())
    return [s for s in SLOTS if counts[s] == m] if m else []


H2H_FLIP = 66       # head-to-head win % at which the head-to-head leader overrules the better tip %
H2H_MIN = 2         # meetings needed before the head-to-head can overrule


def team_stats(a, b):
    """a/b = dicts with first (scores first), fga (shots to 1st make), made (1st shot made). Votes per side."""
    v = {"first": a["first"] - b["first"], "fga": b["fga"] - a["fga"], "made": a["made"] - b["made"]}
    return {k: "a" if x > 1e-9 else "b" if x < -1e-9 else "" for k, x in v.items()}


def decide(ra, rb, hh, sa, sb, flip=None, least=None):
    """The ladder. Returns (side, step, votes).
    both     better tip % and leads the head-to-head
    tip      better tip %, never faced each other
    h2h      better tip %, but the other jumper has won 66%+ of their meetings: take the other jumper
    close    better tip %, head-to-head tied, under 66% the other way, or only one meeting: stay with tip %
    stats    no tip history, or tip % exactly level: team stats break it
    """
    flip, least = H2H_FLIP if flip is None else flip, H2H_MIN if least is None else least
    votes = team_stats(sa, sb)
    if sum(ra) and sum(rb) and ra[0] * sum(rb) != rb[0] * sum(ra):
        side = "a" if ra[0] * sum(rb) > rb[0] * sum(ra) else "b"
        mine, theirs = hh if side == "a" else hh[::-1]
        if not mine + theirs:
            return side, "tip", votes
        if mine > theirs:
            return side, "both", votes
        if mine + theirs >= least and 100 * theirs / (mine + theirs) >= flip:
            return "b" if side == "a" else "a", "h2h", votes
        return side, "close", votes
    n = {s: list(votes.values()).count(s) for s in "ab"}
    if n["a"] == n["b"]:
        return None, "none", votes
    return "a" if n["a"] > n["b"] else "b", "stats", votes
