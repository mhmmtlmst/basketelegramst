from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Any
import requests
import yaml

try:
    from config.settings import load_settings as _repo_load_settings
except Exception:
    _repo_load_settings = None


def _load_backtest_settings(path: str = "config/settings.yml") -> dict[str, Any]:
    if _repo_load_settings is not None:
        try:
            return _repo_load_settings(path)
        except TypeError:
            return _repo_load_settings()

    cfg_path = Path(path)
    if cfg_path.exists():
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data

    return {
        "bankroll": {"default_stake_try": 600},
        "model": {},
        "filters": {},
    }
