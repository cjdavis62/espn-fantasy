"""Report files: CSV tables, JSON and plain-text summaries, one module per topic.

Everything is importable from here, e.g. `from fantasy_report import output; output.summary_text(...)`.
"""
from .backtest import backtest_text
from .myteam import myteam_json, myteam_text
from .outlook import outlook_status, outlook_text, path_text, paths_text, write_outlook_csv
from .storylines import storylines_text, write_power_csv
from .suggestions import trades_json, trades_text, write_suggestions
from .weekly import (
    consistency_text,
    example_lines,
    fit_lines,
    lineup_calls_text,
    schedules_text,
    standings_order,
    strength_text,
    summary_text,
    swap_text,
    write_consistency_csv,
    write_lineup_calls_csv,
    write_luck_csv,
    write_positions_csv,
    write_schedules_csv,
    write_strength_csv,
    write_swap_csv,
)

__all__ = [
    "backtest_text", "consistency_text", "example_lines", "fit_lines", "lineup_calls_text", "myteam_json",
    "myteam_text", "outlook_status", "outlook_text", "path_text", "paths_text", "schedules_text",
    "standings_order", "storylines_text", "strength_text", "summary_text", "swap_text", "trades_json",
    "trades_text", "write_consistency_csv", "write_lineup_calls_csv", "write_luck_csv", "write_outlook_csv",
    "write_positions_csv", "write_power_csv", "write_schedules_csv", "write_strength_csv", "write_suggestions",
    "write_swap_csv"
]
