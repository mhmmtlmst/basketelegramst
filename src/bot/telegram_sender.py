import requests


def format_signal_message(
    match_info: dict,
    selections: list[dict],
    stake_try: float,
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
            f"• <b>{sel['selection_code']}{line_str}</b> @ <code>{sel['odds']:.2f}</code> "
            f"| Puan: <b>{sel['score']}/100</b> | EV: <code>{sel['expected_value']*100:+.1f}%</code> "
            f"| Pay: <code>{stake_try:.0f} TL</code>"
        )
    return "\n".join(lines)


def send_signal_with_buttons(
    bot_token: str,
    chat_id: str,
    signal_id: str,
    text: str,
) -> dict:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Aldım", "callback_data": f"ACT|TAKEN|{signal_id}"},
                {"text": "⏭️ Pas Geçtim", "callback_data": f"ACT|PASSED|{signal_id}"},
            ],
            [
                {"text": "🏆 Kazandı", "callback_data": f"RES|WON|{signal_id}"},
                {"text": "❌ Kaybetti", "callback_data": f"RES|LOST|{signal_id}"},
            ],
        ]
    }
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "reply_markup": keyboard,
    }
    resp = requests.post(url, json=payload, timeout=15)
    resp.raise_for_status()
    return resp.json()
