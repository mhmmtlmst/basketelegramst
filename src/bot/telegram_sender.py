from datetime import datetime
import requests


def _format_kickoff_tr(raw_kickoff: object) -> str:
    text = str(raw_kickoff or "").strip()
    if not text:
        return "-"

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
        "%Y/%m/%d %H:%M",
    ):
        try:
            return datetime.strptime(text, fmt).strftime("%d.%m.%Y %H:%M")
        except ValueError:
            continue

    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return text


def _format_margin_label(margin_home: float, home_name: str, away_name: str) -> str:
    if margin_home > 0.05:
        return f"{home_name} +{margin_home:.1f} farkla önde"
    if margin_home < -0.05:
        return f"{away_name} +{abs(margin_home):.1f} farkla önde"
    return "0.0 (Başabaş / Denge)"


def _fmt_tier(label: str, tier: dict) -> str:
    settled = int(tier.get("settled", 0))
    won = int(tier.get("won", 0))
    rate = float(tier.get("win_rate_pct", 0.0))
    if settled == 0:
        return f"• {label}: <code>Veri yok</code>"
    return f"• {label}: <b>%{rate:.1f}</b> ({won}/{settled})"


def format_signal_message(
    match_info: dict,
    selections: list[dict],
    stake_try: float,
    stats: dict,
    stake_pct: float = 2.0,
) -> str:
    _ = (stake_try, stats)
    kickoff_tr = _format_kickoff_tr(match_info.get("kickoff_local"))
    margin_label = _format_margin_label(
        float(match_info["expected_margin_home"]),
        str(match_info["home_name"]),
        str(match_info["away_name"]),
    )

    header = (
        f"🏀 <b>basketelegramst</b> | <b>{match_info['league']}</b>\n"
        f"📌 <b>{match_info['home_name']} (1) vs {match_info['away_name']} (2)</b>\n"
        f"🕒 Tarih / Saat (TR): <code>{kickoff_tr}</code>\n"
        f"📊 Beklenen Fark: <b>{margin_label}</b>\n"
        f"🔢 Beklenen Toplam Sayı: <code>{match_info['expected_total_points']:.1f}</code> "
        f"(İki takımın toplam sayısı) | Tempo: <code>{match_info['expected_pace']:.1f}</code>\n"
        f"💼 Kasa Payı: <b>%{stake_pct:.1f}</b>\n"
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
            f"| Pay: <b>%{stake_pct:.1f}</b>"
        )

    by_conf = stats.get("by_confidence", {})
    perf_block = (
        f"\n━━━━━━━━━━━━━━━━━━━━\n"
        f"📈 <b>Güven Derecesine Göre Başarı</b>\n"
        f"{_fmt_tier('90+ Güven', by_conf.get('90_plus', {}))}\n"
        f"{_fmt_tier('80+ Güven', by_conf.get('80_plus', {}))}\n"
        f"{_fmt_tier('70+ Güven', by_conf.get('70_plus', {}))}"
    )
    lines.append(perf_block)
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
