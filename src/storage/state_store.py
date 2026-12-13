from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any


def _default_state() -> dict[str, Any]:
    return {
        "signals": {},
        "stats": {},
        "last_run_utc": None,
    }


def load_state(path: str | Path = "data/signals_state.json") -> dict[str, Any]:
    state_path = Path(path)
    if not state_path.exists():
        return _default_state()

    try:
        raw_text = state_path.read_text(encoding="utf-8").strip()
        if not raw_text:
            return _default_state()
        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            return _default_state()
    except Exception:
        return _default_state()

    state = _default_state()
    if isinstance(parsed.get("signals"), dict):
        state["signals"] = parsed["signals"]
    if isinstance(parsed.get("stats"), dict):
        state["stats"] = parsed["stats"]
    if isinstance(parsed.get("last_run_utc"), str) or parsed.get("last_run_utc") is None:
        state["last_run_utc"] = parsed.get("last_run_utc")
    return state


def save_state(state: dict[str, Any], path: str | Path = "data/signals_state.json") -> None:
    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "signals": state.get("signals") if isinstance(state.get("signals"), dict) else {},
        "stats": state.get("stats") if isinstance(state.get("stats"), dict) else {},
        "last_run_utc": state.get("last_run_utc") or datetime.now(timezone.utc).isoformat(),
    }

    tmp_path = state_path.with_suffix(f"{state_path.suffix}.tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp_path, state_path)
