"""Replays the rule game by game since 2024-25, using only what was known before each tip.
Skips each team's first 10 games of a season. Writes backtest.json for the dashboard."""
import collections, json, sys
from engine import *

cache = sys.argv[1] if len(sys.argv) > 1 else "cache"
TEST = [2025, 2026, 2027]
pbp, box, H = load(list(range(TEST[0] - 2, TEST[-1] + 1)), cache)
st = tag_slots(box, H)
G, T = opening(pbp, st, box)
G = G.sort_values(["date", "game_id"])
S = {k: dict(zip(d.slot, d.athlete_id)) for k, d in st.groupby(["game_id", "team_id"])}
P = {(g, t): p for g, t, p in zip(T.game_id, T.team, T.p)}
TS = {(g, t): (w, f, m) for g, t, w, f, m in zip(T.game_id, T.team, T.won, T.fga, T.shot_made)}
SH = {(g, t): p for g, t, p in zip(T.game_id, T.team, T.shot_p)}
C = collections.Counter
starts, mk, sh, rows, games, season = C(), C(), C(), [], [], None
for g in G.itertuples():
    if g.season != season:                       # new season: rebuild the 3-season tip window, fade shares
        season = g.season
        w = G[(G.season < season) & (G.season >= season - 2) & G.tw.notna() & G.tl.notna()]
        W, L, HH = C(w.tw), C(w.tl), C(zip(w.tw, w.tl))
        now, played, allow = C(), C(), collections.defaultdict(C)
        agg = collections.defaultdict(lambda: [0, 0, 0, 0])
        for c in (starts, mk, sh):
            for k in c:
                c[k] *= .4
    la, lb = S.get((g.game_id, g.home), {}), S.get((g.game_id, g.away), {})
    if season in TEST and len(la) == 5 == len(lb) and min(played[g.home], played[g.away]) >= 10:
        J = [max(l.values(), key=lambda p: (now[p], W[p] + L[p], p == l["C"])) for l in (la, lb)]
        ts = [dict(first=x[0] / x[3], fga=x[1] / x[3], made=x[2] / x[3]) for x in (agg[g.home], agg[g.away])]
        arg = (W[J[0]], L[J[0]]), (W[J[1]], L[J[1]]), (HH[J[0], J[1]], HH[J[1], J[0]]), *ts
        side, step, _ = decide(*arg)
        games.append((season, step, arg, g.f_team == g.home))
        if side:
            t, o, l = (g.home, g.away, la) if side == "a" else (g.away, g.home, lb)
            top = top_slots({s: allow[o][s] for s in SLOTS})
            share = {x: (mk[x] + sh[x] + 4.8) / (starts[x] + 12) for x in l.values()}
            best = max(share, key=share.get)
            for s, x in l.items():
                rows.append((season, step, g.game_id, s in top, x == best, x == g.f_player, g.f_team == t))
    for t in (g.home, g.away):
        for x in S.get((g.game_id, t), {}).values():
            starts[x] += 1; mk[x] += P.get((g.game_id, t)) == x; sh[x] += SH.get((g.game_id, t)) == x
        played[t] += 1
        if (g.game_id, t) in TS:
            for i, x in enumerate((*TS[g.game_id, t], 1)):
                agg[t][i] += x
        if g.f_team != t and g.f_slot:
            allow[t][g.f_slot] += 1
    if g.tw == g.tw and g.tl == g.tl and g.tw and g.tl:
        W[g.tw] += 1; L[g.tl] += 1; now[g.tw] += 1; now[g.tl] += 1; HH[g.tw, g.tl] += 1
D = pd.DataFrame(rows, columns=["season", "step", "game", "rule", "best", "hit", "first"])
f = lambda d: dict(n=len(d), hits=int(d.hit.sum()), rate=round(float(d.hit.mean()), 4) if len(d) else 0)
def block(d):
    g = d.drop_duplicates("game")
    return dict(games=len(g), team_first=round(float(g["first"].mean()), 4) if len(g) else 0,
                starter=f(d), rule=f(d[d.rule]), best=f(d[d.best]),
                both=f(d[d.rule & d.best]), rule_only=f(d[d.rule & ~d.best]))
out = dict(block(D), all_games=len(games), steps={k: block(D[D.step == k]) for k in ("both", "tip", "h2h", "close", "stats")},
           seasons={str(y): block(d) for y, d in D.groupby("season")})
flips = [(sum(a[2]), (decide(*a, least=1)[0] == "a") == h) for _, _, a, h in games
         if decide(*a, least=1)[1] == "h2h"]     # what a one-meeting minimum would have done
for key, ok in (("one", lambda n: n == 1), ("more", lambda n: n > 1)):
    x = [w for n, w in flips if ok(n)]
    out[key] = dict(n=len(x), hits=sum(x), rate=round(sum(x) / max(1, len(x)), 4))
json.dump(out, open("backtest.json", "w"), indent=1)
if __name__ == "__main__":
    for k, v in [("all", out), *out["steps"].items(), *out["seasons"].items()]:
        print(k, v["games"], v["team_first"], v["starter"]["rate"], v["rule"], v["best"])
    if "--sweep" in sys.argv:                    # when should the head-to-head overrule?
        for name, kw in [("66%, 1+ meetings", dict(least=1)), ("yours: 66%, 2+ meetings", {}),
                         ("66%, 3+ meetings", dict(least=3)), ("66%, 4+ meetings", dict(least=4)),
                         ("never overrule", dict(flip=101))]:
            z = [((s == "a") == h, p) for (s, p, _), h in ((decide(*a, **kw), h) for _, _, a, h in games) if s]
            f = [w for w, p in z if p == "h2h"]
            print(name, len(z), round(sum(w for w, _ in z) / len(z), 4), "| overruled", len(f), round(sum(f) / max(1, len(f)), 3))
        o = collections.defaultdict(list)
        for _, st_, a, h in games:
            if st_ == "h2h":
                o[min(sum(a[2]), 4)].append((decide(*a)[0] == "a") == h)
        print("overruled by meetings", {k: (len(v), round(sum(v) / len(v), 3)) for k, v in sorted(o.items())})
