"""Charts for the weekly report, drawn with matplotlib.

Each panel function draws onto a given Axes, so panels can be combined into
one shareable image (weekly_report) or saved one at a time.
Blue means above expectations / above average; red means below.
"""
from __future__ import annotations

import textwrap
from pathlib import Path
from typing import cast

import matplotlib

matplotlib.use("Agg")  # render to files only; no window needed
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import PercentFormatter
from matplotlib.transforms import offset_copy

from .lineups import InjuryCost, LineupCalls, StarterInjury, describe
from .outlook import SHRINK, Outlook
from .schedules import ExampleSeason, ScheduleOdds, StandingsFit
from .stats import Consistency, PositionTable, Record, ScheduleStrength, TeamSummary
from .storylines import Storylines
from .text import example_games, example_headline, example_runner_up, ordinal, percent

# Palette (light surface)
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
UP = "#2a78d6"     # lucky / above average
DOWN = "#e34948"   # unlucky / below average
INJURY = "#f2a3a2"  # the injured-starter part of points left on the bench (a lighter DOWN)
NEUTRAL = "#f0efec"
DIVERGING = LinearSegmentedColormap.from_list(
    "luck", ["#b02a2a", DOWN, "#f4b3b2", NEUTRAL, "#9ec5f4", UP, "#184f95"]
)

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10,
    "text.color": INK,
    "axes.labelcolor": INK_2,
    "axes.edgecolor": AXIS,
    "axes.facecolor": SURFACE,
    "figure.facecolor": SURFACE,
    "xtick.color": MUTED,
    "ytick.color": INK,
    "xtick.labelcolor": MUTED,
})


def _above(ax: Axes):
    """A transform 8 points above the axes, for legends that sit over a chart."""
    return offset_copy(ax.transAxes, cast(Figure, ax.figure), y=8, units="points")


def _heading(ax: Axes, title: str, subtitle: str, height: float) -> None:
    """Title and subtitle stacked above the axes; `height` is the gap in points."""
    ax.annotate(title, xy=(0, 1), xycoords="axes fraction", xytext=(0, height + 16),
                textcoords="offset points", fontsize=13, fontweight="semibold", va="bottom")
    ax.annotate(subtitle, xy=(0, 1), xycoords="axes fraction", xytext=(0, height),
                textcoords="offset points", fontsize=9.5, color=INK_2, va="bottom")


def _style(ax: Axes) -> None:
    """Shared chrome: hairline x-grid, no box."""
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0, labelsize=10.5)
    ax.tick_params(axis="x", length=0)


def _color(value: float) -> str:
    return UP if value >= 0 else DOWN


def luck_chart(ax: Axes, rows: list[TeamSummary]) -> None:
    """Dumbbell: all-play win % (ring) -> actual win % (dot), luckiest at the top."""
    # Luckiest first, ties by name (the same order as the luck table), then
    # reversed because matplotlib draws rows bottom-up.
    rows = sorted(rows, key=lambda r: (-r.luck_wins, r.team.label))[::-1]
    y = range(len(rows))
    for i, r in zip(y, rows, strict=True):
        color = _color(r.luck_wins)
        ax.plot([r.all_play.pct, r.actual.pct], [i, i], color=color, linewidth=2.5,
                solid_capstyle="round", zorder=2)
        ax.scatter(r.all_play.pct, i, s=70, facecolor=SURFACE, edgecolor=MUTED,
                   linewidth=1.8, zorder=3)
        ax.scatter(r.actual.pct, i, s=80, color=color, edgecolor=SURFACE, linewidth=2, zorder=4)
        ax.text(1.04, i, f"{r.luck_wins:+.1f}", va="center", ha="right", fontsize=10,
                fontweight="semibold", color=INK, transform=ax.get_yaxis_transform())
        ax.text(1.14, i, f"{r.actual}", va="center", ha="right", fontsize=9.5,
                color=INK_2, transform=ax.get_yaxis_transform())
        ax.text(1.30, i, f"{r.all_play}", va="center", ha="right", fontsize=9.5,
                color=MUTED, transform=ax.get_yaxis_transform())

    top = len(rows) - 0.25
    for x, label in ((1.04, "Wins vs\nexpected"), (1.14, "Actual"), (1.30, "All-play")):
        ax.text(x, top, label, ha="right", va="bottom", fontsize=8.5, color=MUTED,
                transform=ax.get_yaxis_transform())

    ax.set_yticks(list(y), [r.team.label for r in rows])
    ax.set_ylim(-0.6, len(rows) - 0.2)
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.axvline(0.5, color=AXIS, linewidth=1, zorder=1)
    _style(ax)
    _heading(ax, "Schedule luck", "Win % against a neutral schedule vs. actual win %", 34)
    ax.legend(
        handles=[
            Line2D([], [], marker="o", linestyle="", markerfacecolor=SURFACE,
                   markeredgecolor=MUTED, markeredgewidth=1.8, markersize=8,
                   label="All-play (vs. every team, every week)"),
            Line2D([], [], marker="o", linestyle="", color=UP, markersize=8, label="Actual, luckier"),
            Line2D([], [], marker="o", linestyle="", color=DOWN, markersize=8, label="Actual, unluckier"),
        ],
        loc="lower left", bbox_to_anchor=(0, 1),
        bbox_transform=_above(ax), ncol=3, frameon=False,
        fontsize=8.5, handletextpad=0.3, columnspacing=1.2, borderaxespad=0,
    )


def scoring_chart(ax: Axes, rows: list[TeamSummary]) -> None:
    """Diverging bars: points per game above/below the league average."""
    rows = sorted(rows, key=lambda r: r.points_vs_league)
    league_avg = rows[0].avg_points - rows[0].points_vs_league
    diffs = [r.points_vs_league for r in rows]
    ax.barh(range(len(rows)), diffs, height=0.55, color=[_color(d) for d in diffs], zorder=2)
    span = max(abs(d) for d in diffs)
    for i, r in enumerate(rows):
        pad = span * 0.04
        x = r.points_vs_league + (pad if r.points_vs_league >= 0 else -pad)
        ax.text(x, i, f"{r.avg_points:.1f}", va="center",
                ha="left" if r.points_vs_league >= 0 else "right", fontsize=9.5, color=INK_2)
    ax.set_yticks(range(len(rows)), [r.team.label for r in rows])
    ax.set_xlim(-span * 1.35, span * 1.35)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.axvline(0, color=INK_2, linewidth=1, zorder=3)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:+.0f}" if v else "avg")
    _style(ax)
    _heading(ax, "Points per game", f"Difference from the league average of {league_avg:.1f}", 34)


def position_chart(ax: Axes, table: PositionTable, rows: list[TeamSummary]) -> None:
    """Heatmap: points per week above/below the league average at each position."""
    rows = sorted(rows, key=lambda r: -r.avg_points)
    rows = [r for r in rows if r.team.team_id in table.averages]
    grid = [[table.vs_league(r.team.team_id, p) for p in table.positions] for r in rows]
    limit = max(abs(v) for line in grid for v in line) or 1
    ax.imshow(grid, cmap=DIVERGING, norm=TwoSlopeNorm(0, -limit, limit), aspect="auto")

    for i, line in enumerate(grid):
        for j, value in enumerate(line):
            strong = abs(value) > limit * 0.55
            ax.text(j, i, f"{value:+.1f}", ha="center", va="center", fontsize=9,
                    color="#ffffff" if strong else INK)
    # 2px surface-colored gaps between cells
    ax.set_xticks([x - 0.5 for x in range(1, len(table.positions))], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(rows))], minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2.5)
    ax.tick_params(which="both", length=0)

    ax.set_xticks(range(len(table.positions)),
                  [f"{p}\n{table.league[p]:.1f}" for p in table.positions])
    ax.xaxis.tick_top()
    ax.tick_params(axis="x", colors=INK, labelsize=10, pad=4)
    ax.set_yticks(range(len(rows)), [r.team.label for r in rows])
    ax.tick_params(axis="y", labelsize=10.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    _heading(ax, "Strength by position",
             "Starter points per week vs. the league average (shown under each position). "
             "Teams ordered by points per game.", 36)


SEQUENTIAL = LinearSegmentedColormap.from_list("odds", [NEUTRAL, "#cfe0f7", "#9ec5f4", UP, "#184f95"])


def _fit_note(fig, fit: StandingsFit, labels: dict[int, str], y: float) -> None:
    """Three lines under the heatmap, bottom one at y: how likely the real standings are."""
    share = fit.most_surprising_share
    share_text = f"{share:.0%}" if share >= 0.0095 else "under 1%"
    line = 0.21 / fig.get_figheight()
    fig.text(0.1, y + 2 * line + 0.04 / fig.get_figheight(),
             f"How likely are these standings?  p = {fit.p_value:.3f}  ({fit.verdict})",
             fontsize=11, fontweight="semibold", color=INK, va="bottom")
    fig.text(0.1, y + line,
             f"{fit.p_value:.1%} of random schedules give standings this unlikely or more. "
             f"Log-likelihood {fit.log_likelihood:.1f} vs. {fit.typical:.1f} for a typical random schedule. "
             f"Least likely finish: {labels[fit.most_surprising]} ({share_text} of schedules).",
             fontsize=9, color=INK_2, va="bottom")
    fig.text(0.1, y,
             "Log-likelihood: the sum over teams of ln(share of random schedules giving each team "
             "its actual spot); lower means less likely standings.",
             fontsize=9, color=INK_2, va="bottom")


def _example_wrapped(example: ExampleSeason, labels: dict[int, str]) -> list[str]:
    return textwrap.wrap(example_games(example, labels), 190)


def _example_note(fig, example: ExampleSeason, labels: dict[int, str], y: float) -> None:
    """The least likely first-place season, week by week; bottom line at y (inches)."""
    height = fig.get_figheight()
    lines = [example_runner_up(example, labels)] + _example_wrapped(example, labels)[::-1]
    for k, text in enumerate(lines):
        fig.text(0.1, (y + 0.21 * k) / height, text, fontsize=9, color=INK_2, va="bottom")
    fig.text(0.1, (y + 0.21 * len(lines) + 0.04) / height, example_headline(example, labels),
             fontsize=11, fontweight="semibold", color=INK, va="bottom")


def schedule_chart(path: Path, league_name: str, last_week: int, odds: list[ScheduleOdds],
                   labels: dict[int, str], simulations: int, playoff_teams: int,
                   fit: StandingsFit | None = None, example: ExampleSeason | None = None) -> Path:
    """Heatmap: how often each team finishes in each position across random schedules."""
    n = len(odds)
    base = 2.6 + 0.48 * n                  # figure height without the notes below, in inches
    # Room at the very bottom for the example season: headline, games, runner-up, gap.
    below = 0.21 * (len(_example_wrapped(example, labels)) + 2) + 0.35 if example else 0.0
    extra = (0.95 if fit else 0.0) + below  # room for the notes under the heatmap
    height = base + extra
    fig = plt.figure(figsize=(14, height), dpi=160)
    ax = fig.add_axes((0.1, (0.06 * base + extra) / height, 0.56, (0.86 * base - 1.5) / height))
    grid = [o.distribution for o in odds]
    ax.imshow(grid, cmap=SEQUENTIAL, vmin=0, vmax=max(max(r) for r in grid), aspect="auto")
    top = max(max(r) for r in grid)
    for i, o in enumerate(odds):
        for j, share in enumerate(o.distribution):
            if share >= 0.0095:  # rounds to 1% or more
                ax.text(j, i, f"{share:.0%}", ha="center", va="center", fontsize=8.5,
                        color="#ffffff" if share > top * 0.55 else INK)
            elif share > 0:  # happened, but too rarely to round to 1%
                ax.text(j, i, "<1%", ha="center", va="center", fontsize=8, color=INK_2)
            elif j + 1 in (o.best_rank, o.worst_rank):  # possible (found by search), never drawn at random
                ax.text(j, i, "≈0%", ha="center", va="center", fontsize=8, color=MUTED)
        # outline the team's actual position
        ax.add_patch(plt.Rectangle((o.actual_rank - 1.5 + 0.06, i - 0.5 + 0.06), 0.88, 0.88,
                                   fill=False, edgecolor=INK, linewidth=1.6, zorder=3))
    ax.set_xticks([x - 0.5 for x in range(1, n)], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, n)], minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2.5)
    ax.tick_params(which="both", length=0)
    ax.set_xticks(range(n), [ordinal(k + 1) for k in range(n)])
    ax.xaxis.tick_top()
    ax.tick_params(axis="x", colors=INK_2, labelsize=9.5)
    ax.set_yticks(range(n), [f"{labels[o.team_id]}  ({ordinal(o.actual_rank)})" for o in odds])
    ax.tick_params(axis="y", labelsize=10.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    if playoff_teams and playoff_teams < n:
        ax.axvline(playoff_teams - 0.5, color=INK_2, linewidth=1.2, linestyle=(0, (3, 2)), zorder=4)

    columns = [(1.10, "Best\npossible"), (1.20, "Worst\npossible"),
               (1.33, "Actual spot\nor better"), (1.45, "Playoff\nodds")]
    if not playoff_teams:
        columns = columns[:3]
    for x, label in columns:
        ax.text(x, -0.75, label, ha="right", va="bottom", fontsize=8.5, color=MUTED,
                transform=ax.get_yaxis_transform())
    for i, o in enumerate(odds):
        values = [ordinal(o.best_rank) + ("" if o.best_proven else "?"),
                  ordinal(o.worst_rank) + ("" if o.worst_proven else "?"),
                  f"{o.at_or_better:.0%}", f"{o.playoff_odds:.0%}"]
        # Without playoffs there are three columns: the playoff value is left out.
        for (x, _), value, weight in zip(columns, values, ("normal", "normal", "semibold", "normal"), strict=False):
            ax.text(x, i, value, ha="right", va="center", fontsize=10, fontweight=weight,
                    color=INK, transform=ax.get_yaxis_transform())

    note = (f"{simulations:,} random schedules: the league's real schedule with teams shuffled into it. "
            "Same weekly scores; only opponents change. ")
    note += "Outlined: actual position."
    if playoff_teams:
        note += f" Dashed line: playoff cut ({playoff_teams} teams)."
    _heading(ax, "Schedule randomizer: finishing position with other schedules", note, 30)
    footnote = ("Best/worst possible: the highest and lowest finish any schedule allows, even if it's very rare. "
                "<1%: under 1% of random schedules. ≈0%: never came up at random, but a schedule for it exists. "
                "Blank: never came up at random.")
    if any(not (o.best_proven and o.worst_proven) for o in odds):
        footnote += " ?: found by search, not proven to be the limit."
    fig.text(0.1, (0.015 * base + below) / height, footnote, fontsize=8.5, color=MUTED)
    if fit:
        _fit_note(fig, fit, labels, (0.015 * base + 0.32 + below) / height)
    if example:
        _example_note(fig, example, labels, 0.015 * base)
    fig.text(0.1, 1 - 0.55 / height, league_name, fontsize=18, fontweight="bold", va="top")
    fig.text(0.1, 1 - 1.0 / height, f"Through week {last_week}", fontsize=11,
             color=INK_2, va="top")
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return path


def weekly_report(path: Path, league_name: str, last_week: int,
                  rows: list[TeamSummary], table: PositionTable | None) -> Path:
    """All panels in one image, sized to share in a group chat."""
    has_positions = bool(table is not None and table.averages)
    fig = plt.figure(figsize=(14, 14 if has_positions else 7.5), dpi=160)
    grid = fig.add_gridspec(
        2 if has_positions else 1, 2,
        height_ratios=[1, 1.05] if has_positions else [1],
        width_ratios=[1.35, 1], left=0.075, right=0.97, top=0.865 if has_positions else 0.74,
        bottom=0.05 if has_positions else 0.1, hspace=0.40, wspace=0.62,
    )
    luck_chart(fig.add_subplot(grid[0, 0]), rows)
    scoring_chart(fig.add_subplot(grid[0, 1]), rows)
    if table is not None and has_positions:
        position_chart(fig.add_subplot(grid[1, :]), table, rows)

    fig.text(0.075, 0.968 if has_positions else 0.94, league_name, fontsize=20, fontweight="bold")
    fig.text(0.075, 0.950 if has_positions else 0.90, f"Weekly report, through week {last_week}",
             fontsize=11.5, color=INK_2)
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return path


# -- one-topic images: one chart per file, sized to read on a phone too --------------------


def _panel(n: int, width: float = 12, top: float = 2.1, bottom: float = 1.0, right: float = 0.56):
    """A figure with one row-per-team panel; returns (figure, axes, height in inches).

    `top` and `bottom` are inches kept free for the titles and the footnote."""
    height = top + bottom + 0.42 * n
    fig = plt.figure(figsize=(width, height), dpi=160)
    ax = fig.add_axes((0.13, bottom / height, right, 1 - (top + bottom) / height))
    return fig, ax, height


def _save(fig, path: Path, league_name: str, last_week: int, height: float,
          footnote: str = "") -> Path:
    fig.text(0.13, 1 - 0.45 / height, league_name, fontsize=17, fontweight="bold", va="top")
    fig.text(0.13, 1 - 0.85 / height, f"Through week {last_week}", fontsize=10.5, color=INK_2, va="top")
    if footnote:
        footnote = "\n".join(textwrap.fill(line, 150) for line in footnote.split("\n"))
        fig.text(0.13, 0.15 / height, footnote, fontsize=8.5, color=MUTED, va="bottom", linespacing=1.5)
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)
    return path


def _columns(ax: Axes, n: int, columns: list[tuple[float, str]], rows: list[list[str]],
             bold: int | None = 0) -> None:
    """Right-aligned value columns beside a row-per-team panel (row 0 drawn at the top)."""
    for x, label in columns:
        ax.text(x, n - 0.35, label, ha="right", va="bottom", fontsize=8.5, color=MUTED,
                transform=ax.get_yaxis_transform())
    for i, values in enumerate(rows):
        y = n - 1 - i
        for j, ((x, _), value) in enumerate(zip(columns, values, strict=True)):
            ax.text(x, y, value, ha="right", va="center", fontsize=10,
                    fontweight="semibold" if j == bold else "normal",
                    color=INK if j == bold else INK_2, transform=ax.get_yaxis_transform())


def _legend(ax: Axes, handles: list) -> None:
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1),
              bbox_transform=_above(ax), ncol=len(handles),
              frameon=False, fontsize=8.5, handletextpad=0.4, columnspacing=1.4, borderaxespad=0)


def lineup_calls_chart(path: Path, league_name: str, last_week: int, calls: list[LineupCalls],
                       labels: dict[int, str], hurt: dict[int, list[StarterInjury]] | None = None,
                       injuries: dict[int, InjuryCost] | None = None) -> Path:
    """Bars: points each team left on its bench vs. the best lineup it could have started.
    When the play-by-play could be read, the bench points injured starters account for become a
    second band: the points lost to those injuries vs. the best replacement (bench or free agent)."""
    n = len(calls)
    split = hurt is not None and injuries is not None
    fig, ax, height = _panel(n, top=2.3 if split else 2.0, bottom=(2.2 if split else 1.85) if hurt is not None else 1.3,
                             right=0.5 if hurt is not None else 0.56)
    calls_left: dict[int, float] = {}
    lost: dict[int, float] = {}
    for c in calls:
        cost = (injuries or {}).get(c.team_id) if split else None
        calls_left[c.team_id] = c.left - (cost.from_bench if cost else 0.0)
        lost[c.team_id] = cost.lost if cost else 0.0
    def total(c: LineupCalls) -> float:
        return calls_left[c.team_id] + lost[c.team_id]

    order = sorted(calls, key=lambda c: (total(c), labels[c.team_id]))  # fewest at the top
    left = [total(c) for c in order]
    y = [n - 1 - i for i in range(n)]
    if split:
        injured = [lost[c.team_id] for c in order]
        calls_part = [calls_left[c.team_id] for c in order]
        ax.barh(y, calls_part, height=0.55, color=DOWN, zorder=2)
        ax.barh(y, injured, left=calls_part, height=0.55, color=INJURY, edgecolor=SURFACE,
                linewidth=1.5, zorder=2)
        _legend(ax, [Patch(color=DOWN, label="Start/sit choices"),
                     Patch(color=INJURY, label="Starters hurt mid-game")])
    else:
        ax.barh(y, left, height=0.55, color=DOWN, zorder=2)
    ax.set_xlim(0, max(left + [1]) * 1.08)
    ax.set_ylim(-0.6, n - 0.2)
    ax.set_yticks(y, [labels[c.team_id] for c in order])
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}")
    _style(ax)
    columns = [(1.14, "Left on\nbench"), (1.30, "Lineup\nefficiency"), (1.43, "Perfect\nweeks"),
               (1.53, "Wins\ncost")]
    rows = [[f"{c.left:.1f}", f"{c.efficiency:.1%}", f"{c.perfect_weeks} of {len(c.weeks)}", str(c.wins_cost)]
            for c in order]
    if hurt is not None:
        columns.append((1.72, "Starters hurt\nin game (out)"))
        for row, c in zip(rows, order, strict=True):
            team = hurt.get(c.team_id, [])
            row.append(f"{len(team)} ({sum(not h.returned for h in team)})")
    else:
        columns = [(x * 0.9 + 0.1, label) for x, label in columns]  # no injury column: spread the rest
    _columns(ax, n, columns, rows)
    _heading(ax, "Lineup calls: points left on the bench" + (" and lost to injuries" if split else ""),
             ("Season points lost to start/sit choices and to starters hurt mid-game. Fewest at the top." if split
              else "Season points the best possible lineup from each roster would have added. Fewest at the top."),
             34 if split else 14)
    worst = max(((c, c.worst) for c in calls if c.worst), key=lambda cw: cw[1].left, default=None)
    note = ("Best lineup: the highest-scoring legal lineup from the whole roster (IR excluded), knowing what everyone "
            "scored. Efficiency: points started / best possible.\nWins cost: games lost that the best lineup "
            "would have won.")
    if hurt is not None:
        note += ("\nStarters hurt in game: injured during their NFL game, per ESPN's play-by-play. "
                 "(out): no return logged.")
        if split:
            note += ("\nStarters hurt mid-game (light band): the injured starter's points vs. a bench player who "
                     "could fill the spot (average if several) or, only if the bench had none, the top scorer at the "
                     "position on no roster that week. QB hurt with 2, no bench QB, best free-agent QB scores 20: "
                     "18 points. "
                     "Start/sit choices: points left on the bench, less the injured part.")
    if worst:
        note = f"Costliest call: {labels[worst[0].team_id]}, {describe(worst[1])}.\n" + note
    return _save(fig, path, league_name, last_week, height, note)


def swap_chart(path: Path, league_name: str, last_week: int, grid: dict[int, dict[int, Record]],
               order: list[int], labels: dict[int, str]) -> Path:
    """Heatmap: each team's record with every other team's schedule; color = wins vs. its actual record."""
    n = len(order)
    height = 2.5 + 0.75 + 0.5 * n
    fig = plt.figure(figsize=(max(12, 1.0 * n + 3), height), dpi=160)
    ax = fig.add_axes((0.13, 0.75 / height, 0.84, 1 - 3.25 / height))
    def wins(r: Record) -> float:
        return r.wins + 0.5 * r.ties

    diff = [[wins(grid[a][b]) - wins(grid[a][a]) for b in order] for a in order]
    limit = max([abs(v) for row in diff for v in row] + [1])
    ax.imshow(diff, cmap=DIVERGING, norm=TwoSlopeNorm(0, -limit, limit), aspect="auto")
    for i, a in enumerate(order):
        for j, b in enumerate(order):
            ax.text(j, i, str(grid[a][b]), ha="center", va="center", fontsize=9.5,
                    fontweight="semibold" if i == j else "normal",
                    color="#ffffff" if abs(diff[i][j]) > limit * 0.55 else INK)
        ax.add_patch(plt.Rectangle((i - 0.44, i - 0.44), 0.88, 0.88, fill=False,
                                   edgecolor=INK, linewidth=1.6, zorder=3))
    ax.set_xticks([x - 0.5 for x in range(1, n)], minor=True)
    ax.set_yticks([x - 0.5 for x in range(1, n)], minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2.5)
    ax.tick_params(which="both", length=0)
    ax.set_xticks(range(n), [labels[b] for b in order])
    ax.xaxis.tick_top()
    ax.tick_params(axis="x", colors=INK_2, labelsize=9.5)
    ax.set_yticks(range(n), [labels[a] for a in order])
    ax.tick_params(axis="y", labelsize=10.5)
    for spine in ax.spines.values():
        spine.set_visible(False)
    _heading(ax, "Schedule swap: each team's record with another team's schedule",
             "Row: the team, with its own scores. Column: whose schedule it plays. Outlined: actual record. "
             "Blue: more wins than it has; red: fewer.", 30)
    return _save(fig, path, league_name, last_week, height,
                 "Teams in standings order. Where the column team's opponent was the row team itself, "
                 "the row team plays the column team instead.")


def strength_chart(path: Path, league_name: str, last_week: int, rows: list[ScheduleStrength],
                   labels: dict[int, str]) -> Path:
    """Dumbbell: opponents' usual scoring (ring) -> what they scored against this team (dot)."""
    n = len(rows)
    fig, ax, height = _panel(n, top=2.3)
    league = rows[0].league_avg
    for i, r in enumerate(rows):  # toughest at the top
        yy = n - 1 - i
        color = DOWN if r.faced_vs_league > 0 else UP
        ax.plot([r.opponents_avg, r.faced], [yy, yy], color=color, linewidth=2.5,
                solid_capstyle="round", zorder=2)
        ax.scatter(r.opponents_avg, yy, s=70, facecolor=SURFACE, edgecolor=MUTED, linewidth=1.8, zorder=3)
        ax.scatter(r.faced, yy, s=80, color=color, edgecolor=SURFACE, linewidth=2, zorder=4)
    values = [v for r in rows for v in (r.faced, r.opponents_avg)]
    pad = (max(values) - min(values)) * 0.12 or 1
    ax.set_xlim(min(values) - pad, max(values) + pad)
    ax.set_ylim(-0.6, n - 0.2)
    ax.axvline(league, color=AXIS, linewidth=1, zorder=1)
    ax.set_yticks([n - 1 - i for i in range(n)], [labels[r.team_id] for r in rows])
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}")
    _style(ax)
    _columns(ax, n, [(1.14, "Faced\nper game"), (1.29, "vs league\naverage"), (1.44, "Opponents'\nusual")],
             [[f"{r.faced:.1f}", f"{r.faced_vs_league:+.1f}", f"{r.opponents_avg:.1f}"] for r in rows])
    _heading(ax, "Strength of schedule",
             "Points opponents scored against each team (dot) vs. what those opponents usually score (ring). "
             f"Gray line: league average, {league:.1f}.", 34)
    _legend(ax, [
        Line2D([], [], marker="o", linestyle="", markerfacecolor=SURFACE, markeredgecolor=MUTED,
               markeredgewidth=1.8, markersize=8, label="Opponents' season average"),
        Line2D([], [], marker="o", linestyle="", color=DOWN, markersize=8, label="Faced, tougher than average"),
        Line2D([], [], marker="o", linestyle="", color=UP, markersize=8, label="Faced, easier than average"),
    ])
    return _save(fig, path, league_name, last_week, height,
                 "Toughest schedule at the top. A dot right of its ring: opponents had better weeks than "
                 "usual against this team.")


def consistency_chart(path: Path, league_name: str, last_week: int, rows: list[Consistency],
                      labels: dict[int, str]) -> Path:
    """Strip plot: every weekly score per team, with the average marked, steadiest team at the top."""
    n = len(rows)
    fig, ax, height = _panel(n, top=2.3)
    for i, r in enumerate(rows):
        yy = n - 1 - i
        ax.plot([r.low, r.high], [yy, yy], color=AXIS, linewidth=2, solid_capstyle="round", zorder=1)
        ax.scatter(r.scores, [yy] * len(r.scores), s=40, color=INK_2, alpha=0.6,
                   edgecolor=SURFACE, linewidth=0.8, zorder=2)
        ax.scatter([r.average], [yy], s=200, marker="|", color=UP, linewidth=3, zorder=3)
    ax.set_ylim(-0.6, n - 0.2)
    ax.set_yticks([n - 1 - i for i in range(n)], [labels[r.team_id] for r in rows])
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}")
    _style(ax)
    _columns(ax, n, [(1.13, "Spread\n(± pts)"), (1.25, "Average"), (1.36, "Low"), (1.47, "High")],
             [[f"{r.spread:.1f}", f"{r.average:.1f}", f"{r.low:.1f}", f"{r.high:.1f}"] for r in rows])
    _heading(ax, "Consistency: every weekly score",
             "Steadiest team at the top. Spread: how far a typical week lands from the team's average "
             "(standard deviation).", 34)
    _legend(ax, [
        Line2D([], [], marker="o", linestyle="", color=INK_2, alpha=0.6, markersize=6, label="One week"),
        Line2D([], [], marker="|", linestyle="", color=UP, markersize=12, markeredgewidth=3, label="Average"),
        Line2D([], [], color=AXIS, linewidth=2, label="Low to high"),
    ])
    return _save(fig, path, league_name, last_week, height,
                 f"With {len(rows[0].scores)} weeks played, one unusual week moves the spread a lot.")


def outlook_chart(path: Path, league_name: str, last_week: int, outlook: Outlook, labels: dict[int, str]) -> Path:
    """Bars: each team's playoff odds now, with its odds after a win (dot) and a loss (ring) next week."""
    teams = outlook.teams
    n = len(teams)
    fig, ax, height = _panel(n, top=2.3, right=0.5)
    y = [n - 1 - i for i in range(n)]
    odds = [t.playoff_odds for t in teams]
    ax.barh(y, odds, height=0.55, color=[UP if o >= 0.5 else DOWN for o in odds], alpha=0.85, zorder=2)
    for yy, t in zip(y, teams, strict=True):
        if t.if_win is not None and t.if_lose is not None and t.if_win != t.if_lose:
            ax.plot([t.if_lose, t.if_win], [yy, yy], color=INK_2, linewidth=1.2, zorder=3)
            ax.scatter(t.if_lose, yy, s=46, facecolor=SURFACE, edgecolor=INK_2, linewidth=1.5, zorder=4)
            ax.scatter(t.if_win, yy, s=46, color=INK_2, zorder=4)
    ax.set_xlim(0, 1)
    ax.set_ylim(-0.6, n - 0.2)
    ax.set_yticks(y, [labels[t.team_id] for t in teams])
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    _style(ax)
    _columns(ax, n, [(1.13, "Playoffs"), (1.25, "Proj.\nwins"), (1.37, "First"), (1.62, "Next game")],
             [[percent(t.playoff_odds), f"{t.projected_wins:.1f}", percent(t.first_odds),
               f"v {labels[t.next_opponent]}" if t.next_opponent is not None else "-"] for t in teams])
    weeks = outlook.weeks_left
    if weeks:
        span = f"week {weeks[0]}" if len(weeks) == 1 else f"weeks {weeks[0]}-{weeks[-1]}"
        subtitle = (f"{outlook.simulations:,} simulations of {span}; top {outlook.playoff_teams or n} make it. "
                    "Dot: odds after a win next week; ring: after a loss.")
    else:
        subtitle = "The regular season is over: final standings."
    _heading(ax, "Playoff outlook", subtitle, 34)
    _legend(ax, [Patch(color=UP, label="Likely in (50%+)"), Patch(color=DOWN, label="Likely out"),
                 Line2D([], [], marker="o", linestyle="", color=INK_2, markersize=7, label="If they win next"),
                 Line2D([], [], marker="o", linestyle="", markerfacecolor=SURFACE, markeredgecolor=INK_2,
                        markersize=7, label="If they lose next")])
    return _save(fig, path, league_name, last_week, height,
                 f"Scores are drawn around each team's average so far, pulled {SHRINK:.0%} toward the league average. "
                 "Standings: wins, then points scored. Teams in current standings order.")



TEAM_COLORS = ["#2a78d6", "#e34948", "#2f9e5b", "#b26a00", "#7b4fd0", "#0f8f9e", "#c2417d", "#6b7c1f",
               "#d97706", "#4b5563", "#1d4ed8", "#9f1239", "#047857", "#7c2d12"]


def power_chart(path: Path, league_name: str, last_week: int, story: Storylines, labels: dict[int, str]) -> Path:
    """Bump chart: each team's power rank as of every week, current ranking labelled on the right."""
    weeks = sorted(story.history)
    n = len(story.power)
    fig, ax, height = _panel(n, top=2.3, right=0.62)
    for k, row in enumerate(sorted(story.power, key=lambda r: r.team_id)):
        color = TEAM_COLORS[k % len(TEAM_COLORS)]
        ranks = [story.history[w].get(row.team_id) for w in weeks]
        points = [(w, r) for w, r in zip(weeks, ranks, strict=True) if r is not None]
        ax.plot([w for w, _ in points], [r for _, r in points], color=color, linewidth=2.2, marker="o",
                markersize=4, zorder=2)
        move = "" if row.move == 0 else f"  {'▲' if row.move > 0 else '▼'}{abs(row.move)}"
        ax.text(weeks[-1] + 0.25, row.rank, f"{row.rank}. {labels[row.team_id]}{move}", va="center", fontsize=10,
                color=color, fontweight="semibold")
    ax.set_ylim(n + 0.6, 0.4)
    ax.set_xlim(weeks[0] - 0.3, weeks[-1] + 0.3)
    ax.set_xticks(weeks, [f"Wk {w}" for w in weeks])
    ax.set_yticks(range(1, n + 1), [ordinal(k) for k in range(1, n + 1)])
    _style(ax)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    _heading(ax, "Power rankings, week by week",
             "50% season all-play, 30% all-play over the last 3 weeks, 20% record. ▲▼: places moved this week.", 14)
    return _save(fig, path, league_name, last_week, height,
                 "All-play: a team's score compared with every other team's each week, so schedule luck doesn't count.")
