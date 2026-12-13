import requests


def format_signal_message(
    match_info: dict,
    selections: list[dict],
    stake_try: float,
    stats: dict,
) -> str:
    header = (
        f"🏀 <b>basketelegramst</b> | <b>{match_info['league']}</b> ({match_info['target_window']})\n"
        f"📌 <b>{match_info['home_name']} (1) vs {match_info['away_name']} (2)</b>\n"
        f"🕒 Saat (TR): <code>{match_info['kickoff_local']}</code>\n"
        f"📊 Projeksiyon: Fark <code>{match_info['expected_margin_home']:+.1f}</code> | "
        f"Toplam <code>{match_info['expected_total_points']:.1f}</code> | "
        f"Tempo <code>{match_info['expected_pace']:.1f}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
    )
    lines = [header]
    for sel in selections:
        line_val = sel.get("line")
        if line_val is None:
            line_str = ""
        elif sel["selection_code"] in ("ALT", "UST"):
            line_str = f" ({line_val:g})"
        else:
            line_str = f" ({line_val:+g})"

        lines.append(
            f"• <b>{sel['selection_code']}{line_str}</b> "
            f"| Model Olasılığı: <code>%{sel['model_prob']*100:.1f}</code> "
            f"| Güven: <b>{sel['score']}/100</b> "
            f"| Pay: <code>{stake_try:.0f} TL</code>"
        )

    settled = int(stats.get("settled", 0))
    won = int(stats.get("won", 0))
    lost = int(stats.get("lost", 0))
    win_rate = float(stats.get("win_rate_pct", 0.0))

    if settled > 0:
        perf_line = (
            f"\n━━━━━━━━━━━━━━━━━━━━\n"
            f"📈 Sistem Başarısı: <b>%{win_rate:.1f}</b> ({won}W / {lost}L — {settled} sonuçlanan)"
        )
    else:
        perf_line = (
            f"\n━━━━━━━━━━━━━━━━━━━━\n"
            f"📈 Sistem Başarısı: <b>Henüz sonuçlanan maç yok</b> (0W / 0L)"
        )

    lines.append(perf_line)
    return "\n".join(lines)


def send_signal_message(
    bot_token: str,
    chat_id: str,
    text: str,
) -> dict:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
    }
    resp = requests.post(url, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()
