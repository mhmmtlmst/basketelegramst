from typing import Any
import requests


def _fmt_line(line: float | None) -> str:
    if line is None:
        return ""
    val = float(line)
    return f" ({val:+.1f})" if val != 0 else " (0.0)"


def format_signal_message(
    match_info: dict[str, Any],
    selections: list[dict[str, Any]],
    stake_try: float,
    stats: dict[str, Any],
    stake_pct: float = 2.0,
) -> str:
    league = str(match_info.get("league") or "")
    home_name = str(match_info.get("home_name") or "")
    away_name = str(match_info.get("away_name") or "")
    kickoff = str(match_info.get("kickoff_local") or "-")
    window = str(match_info.get("target_window") or "")

    margin = float(match_info.get("expected_margin_home") or 0.0)
    total_pts = float(match_info.get("expected_total_points") or 0.0)
    pace = float(match_info.get("expected_pace") or 0.0)

    lines: list[str] = [
        f"🏀 <b>[{league}] {home_name} vs {away_name}</b>",
        f"🕒 Saat: <code>{kickoff}</code>" + (f" | Pencere: <code>{window}</code>" if window else ""),
        f"📊 Projeksiyon: Fark <code>{margin:+.1f}</code> | Toplam <code>{total_pts:.1f}</code> | Tempo <code>{pace:.1f}</code>",
        "",
        "🎯 <b>Secimler:</b>",
    ]

    for sel in selections:
        code = str(sel.get("selection_code") or "")
        line_str = _fmt_line(sel.get("line"))
        prob_pct = float(sel.get("model_prob") or 0.0) * 100.0
        score = int(sel.get("score") or 0)
        edge = float(sel.get("edge") or 0.0)
        lines.append(
            f"• <b>{code}{line_str}</b> | Skor: <code>{score}</code> | Olasilik: <code>%{prob_pct:.1f}</code> | Fark/Edge: <code>{edge:.2f}</code>"
        )

    effective_cash = stats.get("effective_cash")
    cash_line = f" | Guncel Kasa: <code>{float(effective_cash):,.0f} TRY</code>" if effective_cash is not None else ""
    lines.extend(
        [
            "",
            f"💰 Onerilen Bahis: <code>{stake_try:,.0f} TRY</code> (<code>%{stake_pct:.1f}</code>){cash_line}",
            (
                f"📈 Gecmis: <code>{stats.get('won', 0)}W / {stats.get('lost', 0)}L</code> "
                f"(<code>%{float(stats.get('win_rate_pct') or 0.0):.1f}</code> | "
                f"Kasa: <code>{float(stats.get('bankroll_delta_pct') or 0.0):+.2f}%</code>)"
            ),
        ]
    )

    return "\n".join(lines)


def send_signal_message(bot_token: str, chat_id: str, text: str) -> bool:
    token = (bot_token or "").strip()
    target_chat = (chat_id or "").strip()
    if not token or not target_chat:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": target_chat,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        return bool(data.get("ok"))
    except Exception as exc:
        print(f"[TELEGRAM] Gonderim hatasi: {exc}")
        return False
