"""Render current connector results and legacy forecast events."""

from datetime import date
from math import isfinite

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
