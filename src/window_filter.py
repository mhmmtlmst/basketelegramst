from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def classify_match_window(
    start_time_utc: datetime,
    now_utc: datetime,
    local_tz_name: str = "Europe/Istanbul",
) -> str | None:
    if start_time_utc.tzinfo is None:
        start_time_utc = start_time_utc.replace(tzinfo=timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    if start_time_utc <= now_utc:
        return None

    local_tz = ZoneInfo(local_tz_name)
    now_local_date = now_utc.astimezone(local_tz).date()
    match_local_date = start_time_utc.astimezone(local_tz).date()

    if match_local_date == now_local_date:
        return "TODAY"
    if match_local_date == now_local_date + timedelta(days=1):
        return "TOMORROW"
    return None
