"""The Book Pressure model.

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
    "green_loss": 8_000_000, "green_pct": 80,
    "yellow_loss": 5_000_000, "yellow_pct": 70,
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
    """Traffic-light status for the spread."""
    sp = read.get("sp") if read else None
    if not sp or "home" not in sp or "away" not in sp:
        return None
    side = "home" if sp["home"][2] >= sp["away"][2] else "away"
    other = "away" if side == "home" else "home"
    pct = sp[side][2]
    res = book_result(read, kickoff, "sp")
    loss = max(0, -res[side])
    if loss >= CFG["green_loss"] or pct >= CFG["green_pct"]:
        status = "green"
    elif loss >= CFG["yellow_loss"] or pct >= CFG["yellow_pct"]:
        status = "yellow"
    else:
        status = "red"
    # how many more % points of the money the money side needs to turn green
    S = res["handle"]
    p = pay(sp[side][1])
    f_loss = (CFG["green_loss"] / S + 1) / (p + 1)
    need = min(CFG["green_pct"], math.ceil(f_loss * 100) if f_loss <= 1 else 101)
    f_y = (CFG["yellow_loss"] / S + 1) / (p + 1)
    ycut = min(CFG["yellow_pct"], math.ceil(f_y * 100) if f_y <= 1 else 101, need - 1)
    return {"status": status, "money_side": side, "lean": other, "money_pct": pct,
            "bets_pct": sp[side][3], "line": sp[side][0], "odds": sp[side][1],
            "book_loss": loss, "book_result": res, "green_at_pct": need, "yellow_at_pct": ycut,
            "points_to_green": max(0, need - pct), "primetime": is_primetime(kickoff)}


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
    """Return graded record for a final game, using the last read before kickoff."""
    if not game.get("final"):
        return None
    read = last_read_before(game)
    c = classify(read, game["kickoff"]) if read else None
    if not c:
        return None
    a, h = game["final"]
    margin = (h - a) if c["money_side"] == "home" else (a - h)
    ats = margin + (c["line"] or 0)
    if ats == 0:
        result = "push"
    else:
        result = "book" if ats < 0 else "money"
    sat = saturday_read(game)
    cs = classify(sat, game["kickoff"]) if sat else None
    return {"status": c["status"], "result": result, "money_side": c["money_side"],
            "money_pct": c["money_pct"], "line": c["line"], "book_loss": c["book_loss"],
            "sat_status": cs["status"] if cs else None}
