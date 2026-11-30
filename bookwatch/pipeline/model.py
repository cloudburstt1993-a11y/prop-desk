"""BookWatch model (v2, backtested on 960 games 2023-2026 of Action Network consensus splits).

Superseded v1 notes kept below for reference.

Idea: when one side of an NFL spread carries so much of the money that the
sportsbooks would lose a lot if it covers, that side has tended to fail.

  money side   = the side of the spread with the larger % of DraftKings handle
  book loss    = estimated dollars all legal US books lose if the money side covers
  GREEN        = book loss >= $8M  OR  money side has >= 80% of the handle
  YELLOW       = book loss >= $5M  OR  money side has >= 70% (one push from green)
  RED          = neither
  The model's lean on a GREEN game is the other side (the book's side).
"""
import math
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
DEN = ZoneInfo("America/Denver")

CFG = {
    # 2026 legal NFL handle $29.5B (AGA) minus Super Bowl $1.76B (AGA), other playoffs ~$3B and
    # futures/preseason ~$1.5B (assumed) = ~$23.2B over the regular-season schedule.
    "avg_sunday_game_handle": 59_000_000,
    "primetime_mult": 3.0,     # ESPN BET: prime-time games draw nearly 3x a Sunday-afternoon game
    "spread_share": 0.25,      # share of a game's handle on straight spread bets (assumed)
    "ml_share": 0.15,          # share on straight moneyline bets (assumed)
    "green_sp": 65, "green_ml": 70,      # home team's share of spread money / moneyline money
    "yellow_sp": 55, "yellow_ml": 60,
}


def pay(odds):
    odds = odds or -110
    return odds / 100 if odds > 0 else 100 / -odds


def is_primetime(kickoff):
    t = datetime.fromisoformat(kickoff.replace("Z", "+00:00")).astimezone(ET)
    return t.weekday() != 6 or t.hour >= 19


def market_handle(kickoff, market):
    g = CFG["avg_sunday_game_handle"] * (CFG["primetime_mult"] if is_primetime(kickoff) else 1)
    return g * (CFG["spread_share"] if market == "sp" else CFG["ml_share"])


def book_result(read, kickoff, market):
    """Estimated book profit (+) / loss (-) if each side wins. read[market][side] = [.., odds, handle, bets]."""
    m = read.get(market) if read else None
    if not m or "home" not in m or "away" not in m:
        return None
    H = market_handle(kickoff, market)
    oi = 1 if market == "sp" else 0
    out = {"handle": round(H)}
    for side in ("home", "away"):
        f = m[side][oi + 1] / 100
        out[side] = round((1 - f) * H - f * H * pay(m[side][oi]))
    return out


def classify(read, kickoff):
    """Traffic light for the "public piles on the home team" pattern.

    GREEN  = home team has >= 65% of the spread money AND >= 70% of the moneyline money.
             Lean: the road team against the spread (the books' side).
    YELLOW = home team has >= 55% of the spread money and >= 60% of the moneyline money (getting close).
    RED    = neither.
    """
    sp = read.get("sp") if read else None
    ml = read.get("ml") if read else None
    if not sp or "home" not in sp or "away" not in sp or sp["home"][2] is None:
        return None
    H = sp["home"][2]
    M = ml["home"][1] if ml and "home" in ml and ml["home"][1] is not None else 0
    g_sp, g_ml, y_sp, y_ml = CFG["green_sp"], CFG["green_ml"], CFG["yellow_sp"], CFG["yellow_ml"]
    status = "green" if H >= g_sp and M >= g_ml else "yellow" if H >= y_sp and M >= y_ml else "red"
    money_side = "home" if sp["home"][2] >= sp["away"][2] else "away"
    res = book_result(read, kickoff, "sp")
    return {"status": status, "lean": "away", "home_sp": H, "home_ml": M,
            "need_sp": max(0, g_sp - H), "need_ml": max(0, g_ml - M),
            "money_side": money_side, "money_pct": sp[money_side][2], "bets_pct": sp[money_side][3],
            "line": sp["home"][0], "odds": sp["home"][1],
            "book_loss": max(0, -res["home"]) if res else 0, "book_result": res,
            "primetime": is_primetime(kickoff)}


def last_read_before(game, cutoff=None):
    cutoff = cutoff or game["kickoff"]
    rs = [r for r in game["reads"] if r["t"] <= cutoff]
    return rs[-1] if rs else None


def saturday_read(game):
    ko = datetime.fromisoformat(game["kickoff"].replace("Z", "+00:00"))
    best = None
    for r in game["reads"]:
        t = datetime.fromisoformat(r["t"].replace("Z", "+00:00"))
        if t <= ko and t.astimezone(DEN).weekday() == 5 and (ko - t).days < 7:
            best = r
    return best


def grade(game):
    """Grade a final game on its last reading before kickoff. result 'book' = home team failed to cover."""
    if not game.get("final"):
        return None
    read = last_read_before(game)
    c = classify(read, game["kickoff"]) if read else None
    if not c:
        return None
    a, h = game["final"]
    ats = (h - a) + (c["line"] or 0)
    result = "push" if ats == 0 else ("book" if ats < 0 else "money")
    sat = saturday_read(game)
    cs = classify(sat, game["kickoff"]) if sat else None
    return {"status": c["status"], "result": result, "home_sp": c["home_sp"], "home_ml": c["home_ml"],
            "line": c["line"], "book_loss": c["book_loss"], "sat_status": cs["status"] if cs else None}
