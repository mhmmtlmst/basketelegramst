import json
from pathlib import Path
from typing import Any


def _default_tiers() -> dict[str, dict[str, Any]]:
    return {
        "90_plus": {"won": 0, "lost": 0, "settled": 0, "win_rate_pct": 0.0},
        "80_plus": {"won": 0, "lost": 0, "settled": 0, "win_rate_pct": 0.0},
        "70_plus": {"won": 0, "lost": 0, "settled": 0, "win_rate_pct": 0.0},
    }


def _default_state() -> dict[str, Any]:
    return {
        "bot_name": "basketelegramst",
        "last_run_utc": None,
        "signals": {},
        "stats": {
            "won": 0,
            "lost": 0,
            "settled": 0,
            "win_rate_pct": 0.0,
            "by_confidence": _default_tiers(),
        },
    }


def load_state(path: str = "data/signals_state.json") -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return _default_state()
    data = json.loads(p.read_text(encoding="utf-8"))
    base = _default_state()
    base.update(data)
    if "stats" not in base or not isinstance(base["stats"], dict):
        base["stats"] = _default_state()["stats"]
    if "by_confidence" not in base["stats"] or not isinstance(base["stats"]["by_confidence"], dict):
        base["stats"]["by_confidence"] = _default_tiers()
    for tier_key, tier_def in _default_tiers().items():
        if tier_key not in base["stats"]["by_confidence"]:
            base["stats"]["by_confidence"][tier_key] = dict(tier_def)
    return base


def save_state(state: dict[str, Any], path: str = "data/signals_state.json") -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
