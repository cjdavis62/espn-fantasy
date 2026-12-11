"""Tests never read the real system password store (see fantasy_report.config)."""
import os

os.environ.setdefault("FANTASY_REPORT_NO_KEYRING", "1")
