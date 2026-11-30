"""Action Network consensus public betting splits (% of money and % of tickets, spread/moneyline/total).
Same source as the 2023-2026 backtest, so live readings match what the model was tested on."""
import json
import urllib.request

URL = "https://api.actionnetwork.com/web/v2/scoreboard/nfl?bookIds=15,30"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0 Safari/537.36"}


def _pct(o, k):
    return ((o.get("bet_info") or {}).get(k) or {}).get("percent")


def fetch(extra=""):
    with urllib.request.urlopen(urllib.request.Request(URL + extra, headers=UA), timeout=40) as r:
        data = json.load(r)
    games = []
    for g in data.get("games", []):
        if g.get("status") not in ("scheduled", "inprogress", "complete"):
            continue
        teams = {t["id"]: t for t in g["teams"]}
        name = lambda t: f"{t['abbr']} {t['full_name'].split()[-1]}"
        away, home = teams[g["away_team_id"]], teams[g["home_team_id"]]
        ev = g.get("markets", {}).get("15", {}).get("event", {})
        sp = {o["side"]: o for o in ev.get("spread", [])}
        ml = {o["side"]: o for o in ev.get("moneyline", [])}
        tot = {o["side"]: o for o in ev.get("total", [])}
        if not (sp.get("home") and (_pct(sp["home"], "money") or 0) + (_pct(sp.get("away", {}), "money") or 0) > 0):
            continue
        read = {"src": "an", "num_bets": g.get("num_bets"),
                "sp": {s: [sp[s]["value"], sp[s]["odds"], _pct(sp[s], "money"), _pct(sp[s], "tickets")] for s in sp if s in ("home", "away")}}
        if ml.get("home") and ml.get("away"):
            read["ml"] = {s: [ml[s]["odds"], _pct(ml[s], "money"), _pct(ml[s], "tickets")] for s in ("home", "away")}
        if tot.get("over") and tot.get("under"):
            read["tot"] = {s: [tot[s]["value"], tot[s]["odds"], _pct(tot[s], "money"), _pct(tot[s], "tickets")] for s in ("over", "under")}
        games.append({"away": name(away), "home": name(home), "event_id": f"an{g['id']}",
                      "kickoff": g["start_time"].replace(".000Z", "Z"), "read": read, "status": g["status"]})
    return games
