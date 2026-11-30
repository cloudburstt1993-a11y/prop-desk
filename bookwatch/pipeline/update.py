#!/usr/bin/env python3
"""Pull DraftKings splits when due, grade finished games, and rebuild the site data.

Runs every 30 minutes from GitHub Actions and decides for itself whether to pull:
  - Saturday and Sunday 8:00 AM Mountain (the scheduled reads)
  - about an hour before each kickoff (the read the model is graded on)
  - every 3 hours otherwise, 6 AM-11 PM Mountain, so the board stays fresh
  - always, when started by hand (--force)
"""
import argparse
import csv
import io
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import an
import dk
import model

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
DEN = ZoneInfo("America/Denver")
ET = ZoneInfo("America/New_York")
UA = {"User-Agent": "Mozilla/5.0 BookWatch/1.0"}
NICK = {
    "Cardinals": "ARI", "Falcons": "ATL", "Ravens": "BAL", "Bills": "BUF", "Panthers": "CAR",
    "Bears": "CHI", "Bengals": "CIN", "Browns": "CLE", "Cowboys": "DAL", "Broncos": "DEN",
    "Lions": "DET", "Packers": "GB", "Texans": "HOU", "Colts": "IND", "Jaguars": "JAX",
    "Chiefs": "KC", "Raiders": "LV", "Chargers": "LAC", "Rams": "LA", "Dolphins": "MIA",
    "Vikings": "MIN", "Patriots": "NE", "Saints": "NO", "Giants": "NYG", "Jets": "NYJ",
    "Eagles": "PHI", "Steelers": "PIT", "49ers": "SF", "Seahawks": "SEA", "Buccaneers": "TB",
    "Titans": "TEN", "Commanders": "WAS",
}
SLOTS = {5: "Sat", 6: "Sun"}
MAX_READS = 60


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def nick(team):
    return team.split()[-1]


def game_key(away, home, kickoff):
    d = parse_iso(kickoff).astimezone(ET).date().isoformat()
    return f"{d}_{NICK.get(nick(away), nick(away))}_{NICK.get(nick(home), nick(home))}"


def load(name, default):
    p = DATA / name
    return json.loads(p.read_text()) if p.exists() else default


def save(name, obj):
    (DATA / name).write_text(json.dumps(obj, separators=(",", ":")) + "\n")


# ------------------------------------------------------------------ pulling

def to_read(g, t):
    r = {"t": t}
    for s in g["sides"]:
        sel = s["selection"]
        if s["market"] == "total":
            side = "over" if sel.lower().startswith("over") else "under"
            r.setdefault("tot", {})[side] = [s["line"], s["odds"], s["handle"], s["bets"]]
            continue
        side = "home" if (sel.startswith(g["home"]) or nick(g["home"]) in sel) else "away"
        if s["market"] == "spread":
            r.setdefault("sp", {})[side] = [s["line"], s["odds"], s["handle"], s["bets"]]
        else:
            r.setdefault("ml", {})[side] = [s["odds"], s["handle"], s["bets"]]
    return r


def pull(hist, reason):
    t = iso(now_utc())
    try:
        games = an.fetch()
        for g in games:
            g["read"]["t"] = t
    except Exception as e:
        print("Action Network failed, falling back to DraftKings:", e)
        games = dk.fetch("n7days")
        for g in games:
            g["read"] = dict(to_read(g, t), src="dk")
    for g in games:
        k = game_key(g["away"], g["home"], g["kickoff"])
        rec = hist["games"].setdefault(k, {"away": g["away"], "home": g["home"], "reads": [],
                                           "final": None, "source": "live"})
        rec.update(kickoff=g["kickoff"], event_id=g["event_id"])
        if parse_iso(g["kickoff"]) <= now_utc():
            continue  # live in-game numbers are not used
        rec["reads"].append(g["read"])
        if len(rec["reads"]) > MAX_READS:
            rec["reads"] = rec["reads"][:1] + rec["reads"][-(MAX_READS - 1):]
    hist["meta"].update(last_pull=t, last_reason=reason)
    hist["meta"].setdefault("pulls", 0)
    hist["meta"]["pulls"] += 1
    print(f"pulled {len(games)} games ({reason})")
    return len(games)


# ------------------------------------------------------------------ grading

def espn_scores(day):
    url = ("https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates="
           + day.strftime("%Y%m%d"))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        data = json.load(r)
    out = {}
    for ev in data.get("events", []):
        comp = ev["competitions"][0]
        if not comp.get("status", ev.get("status", {})).get("type", {}).get("completed"):
            continue
        t = {c["homeAway"]: c for c in comp["competitors"]}
        out[(t["away"]["team"]["name"], t["home"]["team"]["name"])] = [int(t["away"]["score"]), int(t["home"]["score"])]
    return out


def nflverse_scores():
    url = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        rows = csv.DictReader(io.StringIO(r.read().decode()))
        return {(x["gameday"], x["away_team"], x["home_team"]): [int(x["away_score"]), int(x["home_score"])]
                for x in rows if x["home_score"]}


def grade_finals(hist):
    cutoff = now_utc() - timedelta(hours=3, minutes=30)
    todo = {k: g for k, g in hist["games"].items() if not g.get("final") and parse_iso(g["kickoff"]) < cutoff}
    if not todo:
        return 0
    found, boards, nv = 0, {}, None
    for k, g in todo.items():
        day = parse_iso(g["kickoff"]).astimezone(ET).date()
        try:
            if day not in boards:
                boards[day] = espn_scores(day)
            sc = boards[day].get((nick(g["away"]), nick(g["home"])))
        except Exception as e:
            print("ESPN failed:", e)
            sc = None
        if sc is None:
            try:
                nv = nv if nv is not None else nflverse_scores()
                sc = nv.get((day.isoformat(), NICK.get(nick(g["away"])), NICK.get(nick(g["home"]))))
            except Exception as e:
                print("nflverse failed:", e)
        if sc:
            g["final"] = sc
            found += 1
            # keep only the reads the record uses: first, Saturday, last before kickoff
            keep = [g["reads"][0]] if g["reads"] else []
            for r in (model.saturday_read(g), model.last_read_before(g)):
                if r and r not in keep:
                    keep.append(r)
            g["reads"] = keep
    print(f"graded {found} of {len(todo)} finished games")
    return found


# ------------------------------------------------------------------ outputs

def due(hist, force):
    if force:
        return "manual"
    now = now_utc()
    loc = now.astimezone(DEN)
    meta = hist["meta"]
    last = parse_iso(meta["last_pull"]) if meta.get("last_pull") else None
    if loc.weekday() in SLOTS and 8 <= loc.hour < 12:
        slot = f"{loc.date()} 08:00"
        if slot not in meta.setdefault("slots_done", []):
            meta["slots_done"] = (meta["slots_done"] + [slot])[-20:]
            return f"scheduled {SLOTS[loc.weekday()]} 8 AM"
    soon = [g for g in hist["games"].values()
            if not g.get("final") and now < parse_iso(g["kickoff"]) <= now + timedelta(minutes=90)]
    if soon and (last is None or now - last >= timedelta(minutes=25)):
        return "pre-kickoff"
    if 6 <= loc.hour < 23 and (last is None or now - last >= timedelta(hours=3)):
        return "routine"
    return None


def build_board(hist):
    now = now_utc()
    out = []
    for k, g in hist["games"].items():
        if g.get("final") or parse_iso(g["kickoff"]) < now - timedelta(hours=4) or not g["reads"]:
            continue
        latest = g["reads"][-1]
        sat = model.saturday_read(g)
        c = model.classify(latest, g["kickoff"])
        out.append({
            "key": k, "away": g["away"], "home": g["home"], "kickoff": g["kickoff"],
            "read_at": latest["t"], "latest": latest, "first": g["reads"][0],
            "sat": sat, "model": c,
            "sat_model": model.classify(sat, g["kickoff"]) if sat else None,
            "ml_result": model.book_result(latest, g["kickoff"], "ml"),
            "started": parse_iso(g["kickoff"]) <= now,
            "early": parse_iso(g["kickoff"]) - now > timedelta(hours=30),
            "trend": [[r["t"], r["sp"]["home"][2]] for r in g["reads"][-24:] if r.get("sp") and "home" in r["sp"]],
        })
    order = {"green": 0, "yellow": 1, "red": 2, None: 3}
    out.sort(key=lambda x: (x["kickoff"], order[(x["model"] or {}).get("status")]))
    return out


def build_record(hist, launched):
    rows = []
    for k, g in hist["games"].items():
        gr = model.grade(g)
        if not gr:
            continue
        live = g.get("source") == "live" and g["kickoff"] >= launched
        rows.append({"key": k, "away": g["away"], "home": g["home"], "kickoff": g["kickoff"],
                     "score": g["final"], "live": live, **gr})
    rows.sort(key=lambda r: r["kickoff"], reverse=True)

    def tally(rs):
        rs = [r for r in rs if r["result"] != "push"]
        w = sum(r["result"] == "book" for r in rs)
        n = len(rs)
        return {"games": n, "book": w, "money": n - w, "pct": round(w / n * 100, 1) if n else None,
                "units": round(w * (100 / 110) - (n - w), 2), "roi": round((w * (100 / 110) - (n - w)) / n * 100, 1) if n else None}

    by = lambda st, live=None: [r for r in rows if r["status"] == st and (live is None or r["live"] == live)]
    weeks = {}
    for r in rows:
        if r["status"] != "green" or r["result"] == "push":
            continue
        wk = parse_iso(r["kickoff"]).astimezone(ET)
        wk = (wk - timedelta(days=(wk.weekday() - 3) % 7)).date().isoformat()  # week starts Thursday
        w = weeks.setdefault(wk, {"week_of": wk, "book": 0, "money": 0})
        w["book" if r["result"] == "book" else "money"] += 1
    return {
        "season": {s: tally(by(s)) for s in ("green", "yellow", "red")},
        "live": {s: tally(by(s, True)) for s in ("green", "yellow", "red")},
        "backtest": {s: tally(by(s, False)) for s in ("green", "yellow", "red")},
        "weeks": sorted(weeks.values(), key=lambda w: w["week_of"]),
        "games": rows[:250],
        "launched": launched,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    hist = load("history.json", {"games": {}, "meta": {}})
    hist.setdefault("meta", {})
    launched = hist["meta"].setdefault("launched", iso(now_utc()))
    reason = due(hist, args.force)
    changed = False
    if reason:
        try:
            changed = pull(hist, reason) > 0 or changed
        except Exception as e:
            print("DraftKings pull failed:", e, file=sys.stderr)
            hist["meta"]["last_error"] = f"{iso(now_utc())} {type(e).__name__}: {e}"
            changed = True
    changed = grade_finals(hist) > 0 or changed
    if not changed and (DATA / "board.json").exists():
        print("nothing to do")
        return
    save("history.json", hist)
    meta = {k: hist["meta"].get(k) for k in ("last_pull", "last_reason", "last_error", "launched", "pulls")}
    meta["built"] = iso(now_utc())
    meta["config"] = model.CFG
    save("board.json", {"meta": meta, "games": build_board(hist)})
    save("record.json", build_record(hist, launched))
    print("site data rebuilt")


if __name__ == "__main__":
    main()
