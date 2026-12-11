# Changelog

## Unreleased

### New
- **Setup screen**: without a league in `league.toml`, the control page asks for the league (ID or
  ESPN address), your name and, for private leagues, the two cookies, checks them with ESPN, and
  saves them (cookies to the password store when available).
- `python -m fantasy_report backtest`: how well the win probabilities predicted this season.
- `season` in `league.toml` is optional: ESPN's current season is used.

### Changed
- The playoff outlook pulls team averages 85% toward the league average (was 30%). A backtest
  showed the old odds were overconfident and did worse than calling every game 50/50.
- Reports go to `out/<season>/`, so a new season can't overwrite the last one.
- A week is saved locally only once it's two weeks old, so ESPN's stat corrections are picked up.
- No trade ideas after the league's trade deadline (when it has one).
- `output.py` is now the `output/` package, and the page is split into `index.html`, `style.css`
  and `app.js`. Trade cards stack on screens under 640 pixels.

## 1.1.0 (2026-12-10)

### New
- **My team**: the control page's first tab, and `python -m fantasy_report myteam`. Your
  matchup with a win probability, start/sit changes by projection, starters who are out or on
  a bye, your playoff path, your best pickups, and trade ideas for your team.
- **Playoff outlook and path to the playoffs**: the rest of the regular season simulated
  10,000 times on the real schedule. Playoff and first-place odds, odds after a win or a loss
  next week, and a rooting guide (the other games that move a team's odds most).
- **Storylines**: power rankings with weekly movement and a chart, season records, close-game
  records, player of the week, and players heating up or cooling off.
- **analysis.json** in every report: everything the report found, machine-readable.
- **Password-store cookies**: `python -m fantasy_report cookies` keeps your ESPN login in
  Windows Credential Manager, macOS Keychain or the Linux Secret Service instead of `ids.txt`.
- `--refresh` re-reads finished weeks from ESPN (after stat corrections).

### Changed
- Waiver pickups are ranked by one number: points per week over the rest of the season (this
  week by projection, later weeks by rest-of-season value).
- Finished weeks are saved locally, so later reports read only the new week; ESPN requests are
  retried when ESPN is busy.
- The control page: errors shown in the page, plain-language settings, raw-data scripts under
  Advanced, reports with readable titles, an At a glance summary and section links,
  keyboard-sortable tables, and chart descriptions for screen readers.
- The older scripts (`fetch_*.py`) read `league.toml` and share the package's ESPN code;
  public leagues need no cookies.

### Fixed
- The control page could cut off its reply when refusing a request, and crashed on JSON that
  wasn't an object.
- Suggestions for a team id the report didn't know crashed instead of being skipped.
- My team's saved lineup showed ESPN's slots instead of the best lineup's.
- Each task's output stream is closed when the task ends.

### Development
- 190+ tests with 100% line and branch coverage; ruff lint, mypy type checks and a
  JavaScript syntax check run on GitHub for Linux and Windows, Python 3.11 to 3.14.

## 1.0.0 (2026-12-09)

First release: weekly report (schedule luck, points per game, strength by position, schedule
randomizer, schedule swap, strength of schedule, consistency, lineup calls and in-game
injuries), waiver and trade suggestions, and a local control page.
