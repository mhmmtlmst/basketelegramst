from datetime import datetime, timedelta, timezone
import re
from pathlib import Path
import requests
import yaml

from src.engine.filters import filter_selections
from src.engine.markets import evaluate_all_markets
from src.engine.projection import TeamInput, build_projection

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _metrics_from_history(
    team_key: str,
    history_by_team: dict[str, list[tuple[float, float]]],
    is_nba: bool,
) -> TeamInput:
    past_games = history_by_team.get(team_key, [])
    # En az 3 gecmis mac yoksa santiye/lig ortalamasiyla muhafazakar baslangic
    if len(past_games) < 3:
        ppg, oppg = (113.5, 113.5) if is_nba else (80.5, 80.0)
    else:
        recent = past_games[-15:]
        ppg = sum(x[0] for x in recent) / len(recent)
        oppg = sum(x[1] for x in recent) / len(recent)

    if is_nba:
        combined = max(180.0, ppg + oppg)
        pace = max(92.0, min(105.0, 98.5 + (combined - 227.0) * 0.14))
    else:
        combined = max(125.0, ppg + oppg)
        pace = max(66.0, min(77.0, 71.0 + (combined - 160.0) * 0.12))

    ortg = (ppg / pace) * 100.0
    drtg = (oppg / pace) * 100.0

    return TeamInput(
        name=team_key,
        side="1",
        pace=round(pace, 2),
        ortg=round(ortg, 2),
        drtg=round(drtg, 2),
        efg_pct=0.53,
        tov_pct=0.14,
        orb_pct=0.27,
        ft_rate=0.24,
        first_half_net_rtg=round((ortg - drtg) * 0.85, 2),
    )


def _fetch_completed_nba_games(days_back: int = 30) -> list[dict]:
    now_utc = datetime.now(timezone.utc)
    games: list[dict] = []
    seen: set[str] = set()

    for d_offset in range(days_back, 0, -1):
        d_str = (now_utc - timedelta(days=d_offset)).strftime("%Y%m%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d_str}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            events = resp.json().get("events", [])
        except Exception:
            continue

        for ev in events:
            ev_id = str(ev.get("id") or "")
            if not ev_id or ev_id in seen:
                continue
            seen.add(ev_id)

            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            if not comp.get("status", {}).get("type", {}).get("completed"):
                continue

            competitors = comp.get("competitors", [])
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_c or not away_c:
                continue

            try:
                hs = float(home_c.get("score"))
                as_ = float(away_c.get("score"))
            except (TypeError, ValueError):
                continue

            dt_raw = ev.get("date") or ""
            try:
                g_dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
                if g_dt.tzinfo is None:
                    g_dt = g_dt.replace(tzinfo=timezone.utc)
            except Exception:
                g_dt = now_utc - timedelta(days=d_offset)

            h_name = str(home_c.get("team", {}).get("displayName") or "Home")
            a_name = str(away_c.get("team", {}).get("displayName") or "Away")

            games.append(
                {
                    "dt": g_dt,
                    "home": h_name,
                    "away": a_name,
                    "home_key": _norm(h_name),
                    "away_key": _norm(a_name),
                    "home_pts": hs,
                    "away_pts": as_,
                }
            )

    games.sort(key=lambda x: x["dt"])
    return games


def _is_hit(sel_code: str, line: float | None, home_pts: float, away_pts: float) -> bool:
    margin = home_pts - away_pts
    total = home_pts + away_pts

    if sel_code == "MS1":
        return margin > 0
    if sel_code == "MS2":
        return margin < 0
    if sel_code == "HMS1" and line is not None:
        return (margin + line) > 0
    if sel_code == "HMS2" and line is not None:
        return (-margin + line) > 0
    if sel_code == "UST" and line is not None:
        return total > line
    if sel_code == "ALT" and line is not None:
        return total < line
    if sel_code == "IY1":
        return margin > 0
    if sel_code == "IY2":
        return margin < 0
    if sel_code == "HIY1" and line is not None:
        return (margin * 0.5 + line) > 0
    if sel_code == "HIY2" and line is not None:
        return (-margin * 0.5 + line) > 0
    if sel_code == "IY_MS_1_1":
        return margin > 0
    if sel_code == "IY_MS_2_2":
        return margin < 0
    return False


def run_backtest(days_back: int = 30) -> None:
    cfg = yaml.safe_load(Path("config/settings.yml").read_text(encoding="utf-8"))
    nba_cfg = cfg["leagues"]["NBA"]
    stake = float(cfg["bankroll"]["total_cash"]) * float(cfg["bankroll"]["base_stake_pct"])
    # Oransiz projeksiyon simule edilen muhafazakar desimal karsilik (~1.85)
    assumed_odds = 1.85

    games = _fetch_completed_nba_games(days_back=days_back)
    print(f"[BACKTEST] Son {days_back} gunde tamamlanmis {len(games)} NBA maci bulundu.")

    # Tarih bazli gecmis havuzu: her mac icin sadece o mactan ONCE oynanan maclar kullanilir
    history_by_team: dict[str, list[tuple[float, float]]] = {}

    total_picks = 0
    wins = 0
    losses = 0
    pnl = 0.0

    for g in games:
        hk = g["home_key"]
        ak = g["away_key"]
        hp = g["home_pts"]
        ap = g["away_pts"]

        # 1) ONCE mevcut gecmis havuzuyla (gelecek/bu mac verisi YOK) projeksiyon uret
        home_in = _metrics_from_history(hk, history_by_team, is_nba=True)
        away_in = _metrics_from_history(ak, history_by_team, is_nba=True)
        away_in.side = "2"

        proj = build_projection(home_in, away_in, regulation_minutes=48)
        scored = evaluate_all_markets(proj, is_nba=True)
        picked = filter_selections(
            scored,
            min_score=int(nba_cfg["min_score"]),
            min_prob=float(nba_cfg["min_prob"]),
            max_signals_per_match=int(nba_cfg["max_signals_per_match"]),
        )

        # 2) Secimleri bu macin gercek sonucuyla degerlendir
        for sel in picked:
            total_picks += 1
            if _is_hit(sel.selection_code, sel.line, hp, ap):
                wins += 1
                pnl += stake * (assumed_odds - 1.0)
            else:
                losses += 1
                pnl -= stake

        # 3) EN SON bu macin sonucunu gecmis havuzuna ekle (sonraki maclar icin)
        history_by_team.setdefault(hk, []).append((hp, ap))
        history_by_team.setdefault(ak, []).append((ap, hp))

    win_rate = (wins / total_picks * 100.0) if total_picks > 0 else 0.0
    print("==========================================")
    print(f"Toplam Sinyal : {total_picks}")
    print(f"Kazanan / Kayıp: {wins}W / {losses}L")
    print(f"Başarı Oranı  : %{win_rate:.1f}")
    print(f"Simüle Net K/Z : {pnl:+.2f} TL (Pay: {stake:.0f} TL, varsayılan {assumed_odds}x)")
    print("==========================================")


if __name__ == "__main__":
    run_backtest(days_back=30)
