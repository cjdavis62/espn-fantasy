"""Wording shared by the text summaries and the charts."""
from __future__ import annotations

from .schedules import ExampleSeason

# Every task ends by printing this, then the folder or file it wrote. The control
# page reads it to link to the result, so both sides use this one constant.
RESULT_MARKER = "Saved to "


def announce(path) -> None:
    """Print where a task saved its results (the control page links to it)."""
    print(f"{RESULT_MARKER}{path}", flush=True)


def ordinal(n: int) -> str:
    """1 -> '1st', 12 -> '12th', 22 -> '22nd'."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def percent(value: float | None) -> str:
    """A share as a whole percent, with "<1%" and ">99%" for odds that would round away; "-" for none."""
    if value is None:
        return "-"
    if 0 < value < 0.005:
        return "<1%"
    if 0.995 <= value < 1:
        return ">99%"
    return f"{value:.0%}"


def example_headline(example: ExampleSeason, labels: dict[int, str]) -> str:
    """One sentence: who has the least likely path to first place, and how likely it is."""
    share = example.share
    odds = ("never came up in the random schedules; the search found it" if share == 0
            else f"{share:.2%} of random schedules" if share < 0.0095
            else f"{share:.0%} of random schedules")
    return (f"Least likely first place: {labels[example.team_id]} "
            f"({ordinal(example.actual_rank)} for real, {example.actual_record}) "
            f"goes {example.record} and finishes first ({odds}).")


def example_games(example: ExampleSeason, labels: dict[int, str]) -> str:
    """The example schedule as one line: week, result, score, opponent."""
    parts = []
    for w in example.weeks:
        if w.opponent_id is None:
            parts.append(f"Wk{w.week} bye")
        else:
            parts.append(f"Wk{w.week} {w.result} {w.points:.1f}-{w.opponent_points:.1f} "
                         f"v {labels[w.opponent_id]}")
    return ", ".join(parts)


def example_runner_up(example: ExampleSeason, labels: dict[int, str]) -> str:
    tie = " (same record; first place goes on total points)" if example.record == example.runner_up_record else ""
    return f"Second in that schedule: {labels[example.runner_up_id]} at {example.runner_up_record}{tie}."
