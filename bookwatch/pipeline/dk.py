"""DraftKings Network public betting splits for the NFL (standard library only).

For every game DK lists: moneyline, spread and total, and for each side the
odds, % of handle (money) and % of bets (tickets), all DK states combined.
"""
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

URL = "https://dknetwork.draftkings.com/draftkings-sportsbook-betting-splits/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/128.0 Safari/537.36")
ET = ZoneInfo("America/New_York")
MARKETS = {"Moneyline": "ml", "Spread": "spread", "Total": "total"}
SKIP = {"Selection", "Odds", "Handle", "Bets", "% Handle", "% Bets"}
DATE_RE = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(\d{1,2})/(\d{1,2})\s*·\s*(\d{1,2}):(\d{2})\s*(AM|PM)\s*ET$", re.I)
ODDS_RE = re.compile(r"^[+\-−]?\d{2,5}$|^EVEN$", re.I)
PCT_RE = re.compile(r"^(\d{1,3})%$")
LINE_RE = re.compile(r"\s([+\-−]?\d+(?:\.\d+)?)$")
EVENT_RE = re.compile(r"/event/(\d+)")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.ids, self._skip, self._buf = [], [], 0, []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag == "a":
            href = dict(attrs).get("href") or ""
            m = EVENT_RE.search(href)
            if m and "outcomes=" not in href and m.group(1) not in self.ids:
                self.ids.append(m.group(1))
        self._flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        self._flush()

    def handle_data(self, data):
        if not self._skip:
            self._buf.append(data)

    def _flush(self):
        txt = "".join(self._buf)
        self._buf = []
        for ln in txt.splitlines():
            ln = ln.strip()
            if ln:
                self.lines.append(ln)

    def close(self):
        super().close()
        self._flush()


def _odds(s):
    s = s.replace("−", "-").upper()
    return 100 if s == "EVEN" else int(s)


def _kickoff(m, now):
    _, mon, day, hh, mm, ap = m.groups()
    hh = int(hh) % 12 + (12 if ap.upper() == "PM" else 0)
    best = None
    for yr in (now.year - 1, now.year, now.year + 1):
        try:
            dt = datetime(yr, int(mon), int(day), hh, int(mm), tzinfo=ET)
        except ValueError:
            continue
        if best is None or abs((dt - now).days) < abs((best - now).days):
            best = dt
    return best.astimezone(timezone.utc)


def parse(html):
    p = _Text()
    p.feed(html)
    p.close()
    lines, now = p.lines, datetime.now(ET)
    games, game, market, i = [], None, None, 0
    while i < len(lines):
        ln = lines[i]
        if ln.endswith(" @") and i + 2 < len(lines) and DATE_RE.match(lines[i + 2]):
            game = {"away": ln[:-2].strip(), "home": lines[i + 1],
                    "kickoff": _kickoff(DATE_RE.match(lines[i + 2]), now).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "sides": []}
            games.append(game)
            market = None
            i += 3
            continue
        if game is not None:
            if ln in MARKETS:
                market = MARKETS[ln]
            elif ln.startswith("Line movement") or ln.startswith("Splits movement"):
                market = None
            elif market and ln not in SKIP:
                c = lines[i:i + 4]
                if len(c) == 4 and ODDS_RE.match(c[1]) and PCT_RE.match(c[2]) and PCT_RE.match(c[3]):
                    line = None
                    if market != "ml":
                        m = LINE_RE.search(c[0])
                        line = float(m.group(1).replace("−", "-")) if m else None
                    game["sides"].append({"market": market, "selection": c[0], "line": line,
                                          "odds": _odds(c[1]), "handle": int(PCT_RE.match(c[2]).group(1)),
                                          "bets": int(PCT_RE.match(c[3]).group(1))})
                    i += 4
                    continue
        i += 1
    for n, g in enumerate(games):
        g["event_id"] = p.ids[n] if n < len(p.ids) else f"{g['away']}@{g['home']}"
    return [g for g in games if g["sides"]]


def fetch(date_range="n7days", max_pages=10):
    seen, out = set(), []
    for page in range(1, max_pages + 1):
        q = {"tb_eg": "88808", "tb_edate": date_range, "tb_emt": "0"}
        if page > 1:
            q["tb_page"] = str(page)
        req = urllib.request.Request(URL + "?" + urllib.parse.urlencode(q),
                                     headers={"User-Agent": UA, "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=40) as r:
            html = r.read().decode("utf-8", "replace")
        new = [g for g in parse(html) if g["event_id"] not in seen]
        if not new:
            break
        for g in new:
            seen.add(g["event_id"])
            out.append(g)
    return out
