# BookWatch

**Live site:** https://raw.githack.com/cloudburstt1993-a11y/prop-desk/main/bookwatch/index.html

Tracks where the public's money is on every NFL spread (DraftKings public betting splits) and estimates how much the sportsbooks lose if that money is right. Games turn **green** when the books' risk is big, **yellow** when they're one push away, and **red** when they're nowhere near. On green games the model leans toward the books' side. The site's home page explains the model and shows its season-to-date record.

## How it updates

`.github/workflows/bookwatch.yml` runs every 30 minutes; `pipeline/update.py` decides whether to pull:

- Saturday and Sunday 8:00 AM Mountain
- about an hour before each kickoff (the reading each game is graded on)
- every 3 hours, 6 AM-11 PM Mountain
- any time you run the workflow by hand: **Actions → BookWatch → Run workflow**

Finished games are graded with ESPN's scoreboard (nflverse as a fallback), and `data/record.json` keeps the season record. Everything uses the Python standard library; there are no API keys.

## The model (`pipeline/model.py`)

- **Money side:** the side of the spread with the larger % of DraftKings handle.
- **Book loss:** money% × handle × payout − (1 − money%) × handle. Handle is about $59M per Sunday-afternoon game (3× in prime time) × 25% on straight spread bets, from the AGA's $29.5B 2026 estimate.
- **Green:** loss ≥ $8M or ≥ 80% of the money. **Yellow:** ≥ $5M or ≥ 70%. **Red:** neither.

2026 Weeks 1-12 backtest (last read before kickoff): green 14-8 for the books' side, yellow 15-15, red 23-31. The cutoffs were chosen after seeing this data, so the live record from launch is the real test.

Research, not betting advice. 21+. 1-800-GAMBLER.

## Files

| Path | What it is |
|---|---|
| `index.html` | The whole site (loads the JSON below) |
| `data/history.json` | Every pull per game, plus final scores |
| `data/board.json` | Upcoming games, colors, dollar estimates |
| `data/record.json` | Season-to-date record by color, every graded game |
| `data/research.json` | The study shown on the Research tab |
| `pipeline/dk.py` | DraftKings splits page parser |
| `pipeline/model.py` | Exposure estimate and the traffic-light rules |
| `pipeline/update.py` | Pull schedule, grading, output files |
