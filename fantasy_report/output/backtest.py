"""The backtest's printout."""
from __future__ import annotations

from ..backtest import Backtest


def backtest_text(bt: Backtest) -> str:
    weeks = f"week {bt.weeks[0]}" if len(bt.weeks) == 1 else f"weeks {bt.weeks[0]}-{bt.weeks[-1]}"
    lines = [f"How well the win probabilities predicted {weeks}, each week from only the weeks before it",
             "(Brier score: lower is better; calling every game 50/50 scores 0.250)", ""]
    width = max(len(s.name) for s in bt.scored) + 2
    lines.append(f"{'Predictor':<{width}}{'Brier':>7}{'Favourite won':>15}{'Games':>7}")
    lines += [f"{s.name:<{width}}{s.brier:>7.3f}{s.favourite_won:>15.0%}{s.games:>7}" for s in bt.scored]
    lines += ["", "Calibration of the outlook's scoring model (when the favourite was given ..., it won ...):"]
    lines += [f"  {c.low:.0%}-{c.low + 0.1:.0%}: given {c.predicted:.0%}, won {c.won:.0%}  ({c.games} games)"
              for c in bt.calibration]
    lines += ["", "One season is a small sample: a few games either way move these numbers."]
    return "\n".join(lines)
