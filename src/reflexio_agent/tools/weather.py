"""Versioned daily forecast returned by the host's Open-Meteo connector."""

from datetime import date
from math import isfinite

from reflexio_agent.tools.reusable import fetch_json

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


def forecast(args, browser):
    location = args["location"]
    unit = args.get("unit", "celsius")
    days = args.get("days", 7)
    lat, lon = args["latitude"], args["longitude"]
    if not (
        isinstance(location, str)
        and 0 < len(location.strip()) <= 160
        and unit in ("celsius", "fahrenheit")
        and type(days) is int
        and 1 <= days <= 16
        and numeric(lat)
        and -90 <= lat <= 90
        and numeric(lon)
        and -180 <= lon <= 180
    ):
        raise ValueError("Use a resolved location, coordinates, temperature unit and 1–16 days.")
    params = dict(
        latitude=lat,
        longitude=lon,
        temperature_unit=unit,
        forecast_days=days,
        timezone="auto",
        daily=FIELDS,
    )
    daily = fetch_json(SOURCE, params, browser)["data"]["daily"]
    return daily_card(daily, location, "°F" if unit == "fahrenheit" else "°C", days)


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


def connector_card(event):
    """Recognize daily Open-Meteo observations from saved tools, including on replay."""
    if not isinstance(event, dict) or event.get("tool") not in ("use_tool", "build_tool"):
        return None
    result = event.get("result")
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
            return daily_card(daily, f"{lat:.2f}°, {lon:.2f}°", unit, 16)
    except (TypeError, ValueError, KeyError):
        pass
    return None
