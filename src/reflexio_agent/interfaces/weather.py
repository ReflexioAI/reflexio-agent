"""Render current connector results and legacy forecast events."""

from datetime import UTC, date, datetime, timedelta
from math import isfinite
from re import fullmatch

SOURCE = "https://api.open-meteo.com/v1/forecast"
FIELDS = "weather_code,temperature_2m_min,temperature_2m_max,precipitation_probability_max"
CONDITIONS = {
    (0,): ("Clear", "clear-day"),
    (1,): ("Mainly clear", "clear-day"),
    (2,): ("Partly cloudy", "partly-cloudy-day"),
    (3,): ("Overcast", "overcast"),
    (45, 48): ("Fog", "fog"),
    (51, 53, 55, 56, 57): ("Drizzle", "drizzle"),
    (61, 63, 65, 66, 67, 80, 81, 82): ("Rain", "rain"),
    (71, 73, 75, 77, 85, 86): ("Snow", "snow"),
    (95, 96, 99): ("Thunderstorms", "thunderstorms"),
}


def numeric(value):
    return type(value) in (int, float) and -1e6 < value < 1e6 and isfinite(value)


def daily_card(daily, location, unit, days):
    dates = daily["time"]
    if not isinstance(dates, list) or not 0 < len(dates) <= days:
        raise ValueError("Invalid forecast dates.")
    rows = []
    for day, code, low, high, rain in zip(
        dates, *(daily[k] for k in FIELDS.split(",")), strict=True
    ):
        day = date.fromisoformat(day).isoformat()
        if not numeric(low) or not numeric(high) or low > high:
            raise ValueError("Daily temperature range unavailable.")
        condition, icon = next(
            (pair for codes, pair in CONDITIONS.items() if code in codes),
            ("Unknown", "not-available"),
        )
        rows.append(
            dict(
                date=day,
                code=code,
                condition=condition,
                icon=icon,
                low=low,
                high=high,
                precipitation=rain if numeric(rain) and 0 <= rain <= 100 else None,
            )
        )
    return dict(
        type="weather.forecast.v1",
        location=location.strip(),
        source=SOURCE,
        source_name="Open-Meteo",
        unit=unit,
        days=rows,
    )


def connector_card(event) -> dict | None:
    """Recognize daily Open-Meteo observations from saved tools, including on replay."""
    if not isinstance(event, dict):
        return None
    result = event.get("result")
    if event.get("tool") == "forecast":
        return (
            result
            if isinstance(result, dict) and result.get("type") == "weather.forecast.v1"
            else None
        )
    if event.get("tool") not in ("use_tool", "build_tool", "run_tool"):
        return None
    if not isinstance(result, dict) or result.get("source") != SOURCE:
        return None
    try:
        data = result["data"]
        units = data["daily_units"]
        unit = units["temperature_2m_min"]
        if unit not in ("°C", "°F") or units["temperature_2m_max"] != unit:
            return None
        daily = dict(data["daily"])
        dates = daily["time"]
        if not isinstance(dates, list) or not 1 <= len(dates) <= 16:
            return None
        daily.setdefault("precipitation_probability_max", [None] * len(dates))
        if "weather_code" not in daily:
            daily["weather_code"] = daily["weathercode"]
        lat, lon = data["latitude"], data["longitude"]
        if numeric(lat) and numeric(lon):
            label = result.get("label")
            location = (
                label
                if isinstance(label, str) and 0 < len(label.strip()) <= 160
                else f"{lat:.2f}°, {lon:.2f}°"
            )
            return daily_card(daily, location, unit, 16)
    except (TypeError, ValueError, KeyError):
        pass
    return None


def for_model(result):
    """Keep each hourly reading beside its local time, leaving tools and replay untouched."""
    if not isinstance(result, dict) or result.get("source") != SOURCE:
        return result
    data = result.get("data")
    if not isinstance(data, dict):
        return result
    series = data.get("hourly")
    if not isinstance(series, dict) or not isinstance(series.get("time"), list):
        return result
    times = series["time"]
    fields = [k for k in series if k != "time"]
    if (
        not times
        or not fields
        or not all(isinstance(series[k], list) and len(series[k]) == len(times) for k in fields)
    ):
        return result
    offset = data.get("utc_offset_seconds")
    relative = {}
    if type(offset) is int and abs(offset) < 86400:
        today = (datetime.now(UTC) + timedelta(seconds=offset)).date()
        relative = {str(today): "today", str(today + timedelta(days=1)): "tomorrow"}
    dates = []
    for i, stamp in enumerate(times):
        if not isinstance(stamp, str) or not fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", stamp):
            return result
        if not dates or dates[-1]["date"] != stamp[:10]:
            dates.append({"date": stamp[:10], "rows": []})
            if stamp[:10] in relative:
                dates[-1]["local_day"] = relative[stamp[:10]]
        dates[-1]["rows"].append([stamp[11:], *(series[k][i] for k in fields)])
    hourly = {"columns": ["time", *fields], "dates": dates}
    return {**result, "data": {**data, "hourly": hourly}}
