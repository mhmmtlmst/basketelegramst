import json
from pathlib import Path
from typing import Any


def load_state(path: str = "data/signals_state.json") -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {
            "bot_name": "basketelegramst",
            "last_run_utc": None,
            "processed_updates_offset": 0,
            "signals": {},
        }
    return json.loads(p.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any], path: str = "data/signals_state.json") -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
