# Fantasy football weekly report

[![Tests](https://github.com/cjdavis62/espn-fantasy/actions/workflows/tests.yml/badge.svg)](https://github.com/cjdavis62/espn-fantasy/actions/workflows/tests.yml)
[![Coverage: 100%](https://img.shields.io/badge/coverage-100%25-brightgreen)](#development)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Builds a weekly report for an ESPN fantasy football league: who has been lucky
or unlucky with their schedule, where each team could have finished with a
different schedule, who scores the most, where each team is strong or weak by
position, and which free agents would help each team. Everything runs from a
local web page with buttons, or from the command line.

![Example report: made-up teams](docs/example-report.png)

Nothing here changes your league: it only reads (no lineup, waiver or trade calls).

## The control page

Double-click `start.bat` (Windows), run `./start.sh` from Git Bash or another
bash terminal, or run:

```
python -m fantasy_report app
```

It opens http://127.0.0.1:8765 in Firefox (or Chrome if Firefox isn't
installed, else your default browser). Keep the console window open while you
use it; close it to stop. The page is only reachable from your own computer.

| Tab | What it does |
|---|---|
| **My team** | Your week at a glance: matchup and win chance, who to start (your best lineup by ESPN's projections, and the swaps from the lineup you've set), starters who are out or on a bye, your playoff odds and path, your best pickups and trade ideas. Press **Refresh my team** to update it. |
| **Run** | The weekly report and suggestions, with plain-language settings. The older raw-data scripts are under **Advanced**. Shows each task's progress as it runs. |
| **Reports** | Everything in `out/`, newest week first. A weekly report opens with an **At a glance** summary and links to each section; tables sort by clicking (or Enter on) a column. |
| **Suggestions** | The three suggested trades, then waiver pickups as one card per team, with a team filter. |

Options: `--port 8800` to use another port, `--no-browser` to not open a tab.

## What it measures

- **All-play record**: each week, every team's score is compared with every
  other team's, not just its opponent's. It shows how a team would do with an
  average schedule.
- **Schedule luck**: actual wins minus the wins the all-play record predicts.
  +2.0 means two more wins than the team's scoring has earned. The chart lists
  teams from luckiest to unluckiest.
- **Points per game**: each team's average, compared with the league average.
- **Strength by position**: average points per week from the starters at each
  position, compared with the league average. Each team is guaranteed its
  dedicated slots (QB, 2 RB, 2 WR, TE); the **FLEX is the worst of the extra
  players**, whatever slot the manager put them in. A team that starts three WR
  has its two best WR counted as WR and its lowest-scoring WR counted as FLEX.
- **Schedule randomizer**: keeps every team's weekly scores and changes only
  who played whom. For each team:
  - **Best / worst possible**: the highest and lowest standings position any
    schedule could give. These are proven limits: a counting check on the
    scores shows nothing better (or worse) exists. If the check can't prove it,
    the result is marked `?` and is the best found by search.
  - **Actual spot or better**: the share of random schedules where the team
    finishes at its real position or higher. Low means the real schedule was
    kind; high means it was harsh.
  - **Playoff odds** and the full spread of finishing positions.
  - **How likely the standings are**: a log-likelihood (the sum over teams of
    the log of how often random schedules gave each team its actual spot) and a
    p-value (the share of random schedules whose standings are as unlikely or
    more). A low p means the real schedule shuffled the standings unusually.

  A possible schedule is the league's real schedule with the teams shuffled
  into its slots, so it keeps the same structure: who plays whom how often,
  rematches and byes. Standings use wins, then total points scored (this
  league's tiebreaker).
- **Playoff outlook and path to the playoffs**: plays out the rest of the
  regular season 10,000 times on the league's real remaining schedule. Each
  team's weekly score is drawn around its average so far, pulled 85% toward the
  league average (season-to-date scoring predicts later weeks only weakly; see
  `backtest` below), with the league's typical
  week-to-week spread. For each team: playoff odds, odds of finishing first,
  projected wins, and its odds **if it wins or loses** its next game. For teams
  still in the race, a **rooting guide** lists the other games next week that
  move its odds most, e.g. "In with a win; 60% with a loss. Root for Casey
  over Drew (57% -> >99%)." "Clinched", "eliminated" and "out with a loss" mean
  no simulation went the other way: as good as certain, but not a proof.
- **Storylines**: power rankings (50% season all-play, 30% all-play over the
  last three weeks, 20% record) with each team's movement and a week-by-week
  chart; season records (highest and lowest scores, biggest win, closest game,
  most points in a loss, fewest in a win); each team's record in close games
  (decided by under 5 points); the player of the week (top-scoring starter);
  and the rostered players heating up or cooling off (last three weeks vs.
  their weeks before, byes and injury weeks left out).
- **Schedule swap**: a grid of each team's record had it played another team's
  schedule, keeping its own scores. When the other team's opponent was the team
  itself, it plays the other team instead. The diagonal is the actual record.
- **Strength of schedule**: points opponents scored against each team per game,
  next to those opponents' season averages. The gap shows whether a team faced
  strong teams, or ordinary teams on their best weeks.
- **Consistency**: every weekly score per team, sorted by spread (the standard
  deviation of weekly scores), with average, low and high.
- **Lineup calls (points left on the bench)**: each week, the best lineup the
  team could have started from its whole roster (IR excluded), knowing what
  everyone scored, minus what the manager actually started. Also shown:
  efficiency (points started as a share of the best possible), perfect weeks,
  and wins cost (games lost that the best lineup would have won).
- **Starters hurt in game**: shown next to the lineup calls. ESPN's fantasy
  data only has each player's current injury status, so this comes from the NFL
  play-by-play, which logs "X was injured during the play" and, if the player
  returns, "X has returned to the game". "Out" means no return was logged.
  Starters are matched by NFL team and play-by-play name (e.g. "D.Achane").
  Finished games are cached in `out/<season>/.cache/nfl/`, so only new games are read.
  If the NFL site can't be reached, the report skips this column.

  On the lineups chart, each bar has two parts. The light band, "starters
  hurt mid-game", is the points lost to injured starters, each compared with
  a replacement. If a bench player could have filled the spot (same position
  or a shared flex; IR and bye-week players don't count), the replacement is
  from the bench: the players the best lineup brings in (if several could, their
  average: bench players with 10 and 20 count as 15). If the best lineup kept
  the injured starter, no bench player would have added points, so nothing is
  lost. Only when the bench had nobody who fits is the
  replacement the top scorer at the position who wasn't on any fantasy roster
  that week. A QB hurt on the first
  play with 2 points, no backup QB on the bench, and a best free-agent QB with
  20 makes an 18-point band. Because free agents count, the band can be bigger
  than the points left on the bench. The dark part, "start/sit choices", is the
  points left on the bench less the part injured starters account for. Free
  agents' weekly scores come from ESPN's player list, one request per week and
  position with an injured starter.
- **Waiver suggestions**: for each team, every free agent is tried on the
  roster and the team's best lineup rebuilt. Each pickup gets one number: points
  per week added over the rest of the fantasy season, this week by ESPN's
  projection and later weeks by rest-of-season value (ESPN's rest-of-season
  projection averaged with points per game so far). Early in the season lasting
  value counts most; in the final week only this week counts. The
  suggested drop is the bench player outside both best lineups with the lowest
  ESPN ownership. At most two suggestions per position per team.
- **Suggested trades**: the three best trades in the league, with no team in
  more than one. A player's value is the average of ESPN's rest-of-season
  projection and his points per game so far. A trade is shown only if:
  - both teams' best lineups gain at least 1 point per game;
  - it's fair: each side gives up about as much value over the best free agent
    at each position as it gets (within 15%);
  - every player has played 3+ games, isn't on IR or ruled out, and isn't a
    kicker or D/ST;
  - it's one-for-one or two-for-one. The team getting one player back isn't
    credited for filling the spot it frees.
  - the league's trade deadline (if it has one) hasn't passed. After it, the
    suggestions say so instead.

Only finished regular-season weeks are counted.

## Setup

Needs Python 3.11 or newer.

```
git clone https://github.com/cjdavis62/espn-fantasy.git
cd espn-fantasy
pip install -e .                       # or: pip install -r requirements.txt
python -m fantasy_report app           # or double-click start.bat
```

The first time, the control page opens on a **setup form**: paste your league's
address from ESPN, add your name, and for a private league your two ESPN cookies
(the form explains where to find them). It checks everything with ESPN before
saving `league.toml` and putting the cookies in your system's password store
(or `ids.txt` if there isn't one).

To set things up by hand instead, copy `league.example.toml` to `league.toml`
and put your league ID in it.

`pip install -e .` also adds a `fantasy-report` command that works like
`python -m fantasy_report`. In `league.toml`, set `manager` to your name or
ESPN display name so **My team** knows which team is yours.

**Private leagues** also need two login cookies from espn.com, `espn_s2` and
`SWID`. In your browser, log in to ESPN, open developer tools, go to
Application (Chrome) or Storage (Firefox), then Cookies, and copy both values
into `ids.txt`:

```
espn_s2:"AEB..."
SWID:"{ABCD-1234-...}"
```

Or set the `ESPN_S2` and `ESPN_SWID` environment variables. These cookies are
your ESPN login: don't share them. `ids.txt` is listed in `.gitignore`.

**Safer: keep the cookies in your system's password store** (Windows Credential
Manager, macOS Keychain, or the Linux Secret Service) instead of a text file:

```
pip install -e ".[keyring]"                          # or: pip install keyring
python -m fantasy_report cookies                     # copies ids.txt into the password store
python -m fantasy_report cookies --delete-cookie-file   # ...and deletes ids.txt afterwards
```

With no `ids.txt`, the command asks for both cookies without showing what you
type. Cookies are looked for in this order: the environment variables, the
password store, then `ids.txt`. When ESPN's cookies expire, run the command
again with the new ones.

## Command line

Everything the page does, you can also type. Run these from this folder.

```
python -m fantasy_report                      # weekly report, through the last finished week
python -m fantasy_report --week 6             # through week 6
python -m fantasy_report --skip-positions     # faster: skips strength by position and lineup calls
python -m fantasy_report --simulations 50000  # more random schedules (0 skips the randomizer)
python -m fantasy_report --refresh           # re-read finished weeks from ESPN (after stat corrections)
python -m fantasy_report suggestions          # three trade ideas and waiver pickups for every team
python -m fantasy_report myteam               # your week: start/sit, matchup, playoff path, pickups, trades
python -m fantasy_report backtest             # how well the win probabilities predicted this season
python -m fantasy_report app                  # the control page
```

The weekly report goes to `out/<season>/report-week<N>/` (each season has its own folder):

| File | Contents |
|---|---|
| `report.png` | the image to share: luck, points per game, strength by position |
| `outlook.png` | playoff odds now, after a win and after a loss next week |
| `power.png` | power rankings, week by week |
| `schedules.png` | the schedule randomizer chart |
| `swap.png` | the schedule swap grid |
| `strength.png` | strength of schedule |
| `consistency.png` | every weekly score, steadiest team first |
| `lineups.png` | lineup calls: points left on the bench |
| `luck.csv` | all-play and actual records, luck, points per game |
| `positions.csv` | average, difference from league average, and rank at each position |
| `schedules.csv` | actual, best and worst position, odds, and the share finishing in each spot |
| `outlook.csv`, `power.csv`, `swap.csv`, `strength.csv`, `consistency.csv`, `lineups.csv` | the numbers behind each chart |
| `summary.txt` | the tables as plain text |
| `analysis.json` | everything above in one machine-readable file, for other tools and later runs |

Each image covers one topic, so it can be shared on its own.

Finished weeks are saved in `out/<season>/.cache/espn/`, so later reports read only the
newest weeks from ESPN. A week is saved only once it's two weeks old, because
ESPN corrects stats for several days after a game. To read every week again
anyway, run with `--refresh`.

Suggestions go to `out/<season>/suggestions-week<N>/` (`suggestions.json`, `.csv`,
`summary.txt`), where N is the upcoming NFL week. The trades are in
`suggestions.json` and `summary.txt`.

The older scripts (`fetch_league.py`, `fetch_overview.py`, `fetch_weekly.py`,
`digest.py`) still work on their own and have buttons under **Raw data**. They
read the same `league.toml` and `ids.txt`.

## Code layout

| File | Job |
|---|---|
| `fantasy_report/config.py` | reads `league.toml` and the login cookies |
| `fantasy_report/espn.py` | reads ESPN (with retries and a cache for finished weeks) and turns the JSON into small data types |
| `fantasy_report/stats.py` | records, luck, points by position (including the flex rule), schedule swap, strength of schedule, consistency |
| `fantasy_report/schedules.py` | the schedule randomizer |
| `fantasy_report/outlook.py` | playoff outlook, if-win / if-lose odds and the rooting guide |
| `fantasy_report/storylines.py` | power rankings, records, close games, player of the week, hot and cold players |
| `fantasy_report/myteam.py` | your week: finding your team, start/sit, the matchup and win probability |
| `fantasy_report/backtest.py` | re-predicts finished weeks to check the win probabilities |
| `fantasy_report/setup.py` | first-time setup: checks the league and cookies with ESPN, then saves them |
| `fantasy_report/lineups.py` | lineup calls (points left on the bench) and starters hurt in game |
| `fantasy_report/nfl.py` | in-game injuries from ESPN's NFL play-by-play |
| `fantasy_report/suggestions.py` | waiver suggestions and the best-lineup builder |
| `fantasy_report/trades.py` | suggested trades |
| `fantasy_report/charts.py` | the report images |
| `fantasy_report/output/` | CSV, JSON and text files, one module per topic (weekly, outlook, storylines, suggestions, myteam, backtest) |
| `fantasy_report/app.py` + `web/` (`index.html`, `style.css`, `app.js`) | the control page (standard library only) |
| `fantasy_report/report.py` | builds the weekly report (no files), then writes its folder and `analysis.json` |
| `fantasy_report/text.py` | wording shared by text and charts, and the line every task ends with |
| `fantasy_report/__main__.py` | command-line entry point |

`stats.py`, `schedules.py`, `lineups.py`, `suggestions.py` and `trades.py` do no network or file work.

## Development

```
pip install -e ".[dev]"
python -m unittest discover -s tests -t .                         # run the tests
python -m coverage run -m unittest discover -s tests -t . && python -m coverage report
```

The tests cover every line and every branch, and `coverage report` fails below
100%. `ruff check .` (lint) and `mypy` (types) must also pass. They never touch the network or a real league: ESPN and the NFL site are
replaced by a small made-up league in `tests/fixtures.py`, and the control
page's tests run its server on a free local port.

Every push and pull request runs the tests on Linux and Windows with Python
3.11 to 3.14 ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)).

## Changes

See [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). Not affiliated with or endorsed by ESPN or the NFL.
