import html
import time
from typing import Any
import requests


def _fmt_line(line: float | None) -> str:
    if line is None:
        return ""
    val = float(line)
    return f" ({val:+.1f})" if val != 0 else " (0.0)"


def _format_window_label(window: str) -> str:
    w = (window or "").strip().upper()
    if w == "LIVE":
        return "Canlı Tahmin"
    return "Maç Öncesi Tahmin"


def _format_margin_prediction(margin: float, home_name: str, away_name: str) -> str:
    if abs(margin) < 0.05:
        return "Başabaş maç bekleniyor"
    winner = html.escape(home_name if margin > 0 else away_name)
    diff = abs(margin)
    return f"{diff:.1f} sayı farkla {winner} kazanır"


def _format_tier_line(label: str, tier_stats: dict[str, Any]) -> str:
    won = int(tier_stats.get("won") or 0)
    lost = int(tier_stats.get("lost") or 0)
    rate = float(tier_stats.get("win_rate_pct") or 0.0)
    return f"  • <b>{label}:</b> <code>{won}W / {lost}L</code> (<code>%{rate:.1f}</code>)"


def format_signal_message(
    match_info: dict[str, Any],
    selections: list[dict[str, Any]],
    stats: dict[str, Any],
    stake_pct: float = 2.0,
) -> str:
    league = html.escape(str(match_info.get("league") or ""))
    home_name = html.escape(str(match_info.get("home_name") or ""))
    away_name = html.escape(str(match_info.get("away_name") or ""))
    kickoff = html.escape(str(match_info.get("kickoff_local") or "-"))
    window_label = html.escape(_format_window_label(str(match_info.get("target_window") or "")))

    margin = float(match_info.get("expected_margin_home") or 0.0)
    total_pts = float(match_info.get("expected_total_points") or 0.0)
    pace = float(match_info.get("expected_pace") or 0.0)

    margin_text = _format_margin_prediction(margin, str(match_info.get("home_name") or ""), str(match_info.get("away_name") or ""))
    by_conf = stats.get("by_confidence") if isinstance(stats.get("by_confidence"), dict) else {}
    s_70 = by_conf.get("70_plus") if isinstance(by_conf.get("70_plus"), dict) else {}
    s_80 = by_conf.get("80_plus") if isinstance(by_conf.get("80_plus"), dict) else {}
    s_90 = by_conf.get("90_plus") if isinstance(by_conf.get("90_plus"), dict) else {}

    lines: list[str] = [
        f"🏀 <b>[{league}] {home_name} vs {away_name}</b>",
        f"🕒 Saat: <code>{kickoff}</code> | <code>{window_label}</code>",
        f"📊 Projeksiyon: <b>{margin_text}</b> | Beklenen Sayı: <code>{total_pts:.1f}</code> | Tempo: <code>{pace:.1f}</code>",
        "",
        "🎯 <b>Seçimler:</b>",
    ]

    for sel in selections:
        code = html.escape(str(sel.get("selection_code") or ""))
        line_str = html.escape(_fmt_line(sel.get("line")))
        prob_pct = float(sel.get("model_prob") or 0.0) * 100.0
        score = int(sel.get("score") or 0)
        edge = float(sel.get("edge") or 0.0)
        lines.append(
            f"• <b>{code}{line_str}</b> | Skor: <code>{score}</code> | Olasılık: <code>%{prob_pct:.1f}</code> | Fark: <code>{edge:.2f}</code>"
        )

    lines.extend(
        [
            "",
            "📈 <b>Geçmiş Performans:</b>",
            _format_tier_line("70+", s_70),
            _format_tier_line("80+", s_80),
            _format_tier_line("90+", s_90),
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
    for attempt in range(3):
        try:
            resp = requests.post(url, json=payload, timeout=15)
            if resp.status_code == 429:
                retry_after = 3
                try:
                    retry_after = int(resp.json().get("parameters", {}).get("retry_after", 3))
                except Exception:
                    retry_after = 3
                time.sleep(max(1, retry_after))
                continue
            resp.raise_for_status()
            data = resp.json()
            if bool(data.get("ok")):
                return True
            return False
        except Exception as exc:
            print(f"[TELEGRAM] Gönderim hatası (deneme {attempt + 1}/3): {exc}")
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    return False
